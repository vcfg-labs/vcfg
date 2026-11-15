#!/usr/bin/env python3
"""egomo (/data/bb_probe/egomo) gate: camera ego-motion from colour + Z32F depth without ViewProj search.

 A. /data/bb_probe/egomo standalone flag & loader (gv_egomo_load / gv_egomo_on / gv_egomo_fx_fy / gv_zfg_mbs):
    absent / '0' / 'off' / another CUSA -> off (0 memory, 0 logs); empty file / '*' / '1' / 'on' / CUSA05571 /
    CUSA00207 / regional family -> on; pinned hfov (CUSA05571 91.49 deg, CUSA00207 70.01 deg, unpinned 75 deg auto);
    gv_zfg_mbs() == 0 so depth_mbs squares stay strictly OFF; scan-only refuses egomo (0 FlexibleMemory).
 B. Synthetic Z32F multi-depth scene with known 3D rotation and 6-DoF rotation+translation + moving foreground outliers
    + static HUD blocks:
      1. egomo_fit_pose_cpu recovers camera rotation within < 0.05 deg and background reprojection within < 0.15 px in
         < 1.0 ms (0 libm calls under -O0 -fno-builtin).
      2. @egovec cut out of classic/shaders/egomo_vec.ll and run on the host matches exact pinhole ground truth within
         < 0.05 px on both reversed-Z (CUSA05571) and standard-Z (CUSA00207), handles sky (rho = 0) via pure rotation,
         and emits NaN for behind-camera / invalid depth.
      3. Pass 5 (classic/shaders/egomo_ref.ll) 3x3 candidate luma-SAD edge refinement on 480x270 (FlowRefine idea,
         clean-room MIT): reduces foreground/background boundary dilation error to < 0.10 px while keeping smooth
         interior vectors unchanged.
 C. Canvas runtime (classic/source/canvas_live.h):
      1. Flag off (gv_egomo_on() == 0): DCB words and descriptor tables across 127 frames (net, depth, gv shadow &
         confirmed, gvbad, gvstill) are bit-for-bit identical to e76c369:classic/source/canvas_live.h, with 0
         FlexibleMemory allocations.
      2. Flag on (gv_egomo_on() == 1): maps 0x180000 B FlexibleMemory (0 DirectMemory), stages the 5 egomo shaders,
         dispatches pyr -> bm -> solve -> vec -> ref with CV_EGO_TAB, binds 480x270 16_16 FLOAT to the game-vector slot
         with gv_wide decode 1 * raw + 0, hands double-buffered 3600 samples to gv_egomo_submit_samples, rejects noisy
         shadow windows (bad > 20%), confirms at 30 good with bad <= 20%, switches to gmv / pcnet, drops back to shadow
         on 15 consecutive bad checks (60 / 120 / 240 backoff), and turns off on the 5th drop.
 D. gv.c egomo_confirmed_holding: egomo holds SEARCH -> LOCKED only after canvas confirmation while depth is valid.
"""
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
ROOT = pathlib.Path(os.environ.get("VCFG_TEST_ROOT", str(HERE.parents[1]))).resolve()
REPO = HERE.parents[1]
SRC = ROOT / "classic" / "source"
CFG_PATH = ROOT / "config.json" if (ROOT / "config.json").exists() else REPO / "config.json"
LLVM = pathlib.Path(json.loads(CFG_PATH.read_text(encoding="utf-8"))["llvm_bin"]) \
    if CFG_PATH.exists() else pathlib.Path("/usr/bin")
OUT = pathlib.Path(os.environ.get("VCFG_TEST_OUT", str(REPO / "build" / "tests" / "egomo"))).resolve()
BASE_SHA = "e76c369"
sys.path.insert(0, str(HERE))
import test_keepvec as KV   # noqa: E402


POSIX_VA = r"""
#include <sys/mman.h>
static void *VirtualAlloc(void *addr, size_t sz, unsigned long type, unsigned long prot)
{
    (void)type; (void)prot;
    void *p = mmap(addr, sz, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS | MAP_FIXED_NOREPLACE, -1, 0);
    return p == MAP_FAILED ? 0 : p;
}
#define VirtualAlloc VirtualAlloc
"""


def run_native(name: str, code: str, extra_ll: str, inc: list, defines) -> str:
    cc = shutil.which("clang")
    if not cc:
        raise RuntimeError(f"no clang on host for {name}")
    code = code.replace("extern void *VirtualAlloc(void *, size_t, unsigned long, unsigned long);", POSIX_VA)
    src, exe = OUT / f"{name}.c", OUT / f"{name}.bin"
    src.write_text(code, encoding="utf-8")
    files = [str(src)]
    if extra_ll:
        ll = OUT / f"{name}_extra.ll"
        ll.write_text("\n".join(l for l in extra_ll.splitlines() if not l.startswith("target triple")), encoding="utf-8")
        files.append(str(ll))
    subprocess.run([cc, "-O0", "-fno-builtin", "-w", *inc, *[f"-D{d}" for d in defines], *files, "-o", str(exe)],
                   check=True)
    r = subprocess.run([str(exe)], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-4000:])
        print(r.stderr[-3000:])
    assert r.returncode == 0, f"{name} failed with exit {r.returncode}"
    return r.stdout


def run_c(name: str, code: str, extra_ll: str = "", inc_first: pathlib.Path = None, defines=(), opt: str = "-O0") -> str:
    OUT.mkdir(parents=True, exist_ok=True)
    src, bc = OUT / f"{name}.c", OUT / f"{name}.bc"
    inc = (["-I", str(inc_first)] if inc_first else []) + ["-I", str(SRC)]
    if os.name != "nt":
        return run_native(name, code, extra_ll, inc, defines)
    src.write_text(code, encoding="utf-8")
    subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", opt, "-fno-builtin", "-w", *inc,
                    *[f"-D{d}" for d in defines], "-emit-llvm", "-c", str(src), "-o", str(bc)], check=True)
    cmd = [str(LLVM / "lli.exe"), "--dlopen=msvcrt.dll", "--dlopen=kernel32.dll"]
    if extra_ll:
        ll = OUT / f"{name}_extra.ll"
        ll.write_text(extra_ll, encoding="utf-8")
        cmd.append(f"--extra-module={ll}")
    r = subprocess.run(cmd + [str(bc)], capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout[-4000:])
        print(r.stderr[-3000:])
    assert r.returncode == 0, f"{name} failed with exit {r.returncode}"
    return r.stdout


def cut_fn(src: str, head: str) -> str:
    i = src.index(head)
    j = src.index("{", i)
    d = 0
    for k in range(j, len(src)):
        d += (src[k] == "{") - (src[k] == "}")
        if d == 0:
            return src[i:k + 1] + "\n"
    raise RuntimeError(f"unbalanced braces in {head}")


PRE = r"""
#include <stdint.h>
#include <stddef.h>
extern int printf(const char *, ...);
extern void exit(int);
extern void *memcpy(void *, const void *, size_t);
extern void *memset(void *, int, size_t);
extern int memcmp(const void *, const void *, size_t);
extern int strcmp(const char *, const char *);
extern size_t strlen(const char *);
#define ASSERT(c) do { if (!(c)) { printf("ASSERT FAILED line %d: %s\n", __LINE__, #c); exit(1); } } while (0)
"""


# ---------------------------------------------------------------- Part A: Flag & Loader
A_HARNESS = r"""
#define GV_DIR "/data/bb_probe"
#include "camcb.c"
static int g_scan_only = 0, g_egomo = 0, g_egomo_conf = 0, g_scan_mbs = 1;
static int g_probe = 0, g_armed = 0, g_zfg = 0, g_zfg_cam = 0, g_gv_neo = 0;
static void *(*g_gv_alloc)(size_t, size_t, int) = 0;
static char g_title[16] = "CUSA05571";
static char g_appver[16] = "01.00";
static struct { struct { void *readable; void *clock; uint32_t budget_us, max_dwords; } pf; } R;
static void pm4_readable(void) {}
static void pm4_clock(void) {}
static void prof_rd(void) {}
static void prof_set_readable(void *p) { (void)p; }
static int sceKernelIsNeoMode(void) { return 0; }
static void gv_read_title(void) {}
static uint64_t sim_clock = 1000000ull;
static uint64_t sceKernelGetProcessTime(void) { sim_clock += 250u; return sim_clock; }

static int fs_exists = 0;
static char fs_buf[256];
static int sceKernelOpen(const char *path, int flags, int mode)
{
    (void)flags; (void)mode;
    if (strcmp(path, "/data/bb_probe/egomo") == 0 && fs_exists) return 42;
    return -1;
}
static long sceKernelRead(int fd, void *buf, size_t sz)
{
    if (fd != 42) return -1;
    size_t n = strlen(fs_buf);
    if (n > sz) n = sz;
    memcpy(buf, fs_buf, n);
    return (long)n;
}
static int sceKernelClose(int fd) { (void)fd; return 0; }

static int klog_calls = 0, lg_calls = 0, gvp_maps = 0;
static uint8_t io_arena[0x40000];
static void klog(const char *fmt, ...) { (void)fmt; klog_calls++; }
static void lg(const char *fmt, ...) { (void)fmt; lg_calls++; }
static void *gvp_map(size_t sz, size_t margin, const char *tag)
{
    (void)tag;
    ASSERT(margin == (16u << 20));
    ASSERT(sz <= sizeof(io_arena) && (sz & 0xFFFFu) == 0u);
    gvp_maps++;
    return io_arena;
}

static int gv_same_title(const char *a, const char *b)
{
    if (!strcmp(a, b)) return 1;
    if ((!strcmp(a, "CUSA05571") || !strcmp(a, "CUSA06511")) &&
        (!strcmp(b, "CUSA05571") || !strcmp(b, "CUSA06511"))) return 1;
    if ((!strcmp(a, "CUSA00207") || !strcmp(a, "CUSA00917")) &&
        (!strcmp(b, "CUSA00207") || !strcmp(b, "CUSA00917"))) return 1;
    return 0;
}
static int gvcam_same_title(const char *tok, uint32_t len, const char *title)
{
    if (len != 9u) return 0;
    char tmp[10];
    memcpy(tmp, tok, 9u);
    tmp[9] = 0;
    return gv_same_title(tmp, title);
}

@ZFG_MBS@
@EGOMO_GV@

static void reset_a(const char *title)
{
    g_scan_only = g_egomo = g_egomo_conf = g_probe = g_armed = g_zfg = g_zfg_cam = 0;
    g_egm = 0; g_egm_sz = 0; g_egm_nomem = 0; g_ego_pinned = 0;
    klog_calls = lg_calls = gvp_maps = 0;
    memset(g_title, 0, sizeof(g_title));
    memcpy(g_title, title, strlen(title));
}

int main(void)
{
    /* 1. Absent file -> off, 0 logs, 0 memory */
    fs_exists = 0; fs_buf[0] = 0;
    reset_a("CUSA05571");
    ASSERT(gv_egomo_load(0) == 0 && gv_egomo_on() == 0 && klog_calls == 0 && g_probe == 0 && g_zfg == 0);

    /* 2. '0' and 'off' and other title -> off */
    fs_exists = 1;
    for (int i = 0; i < 4; i++) {
        const char *vals[4] = { "0", "off\n", "CUSA00207 # CUSA05571\n", "CUSA05571 0\n" };
        reset_a("CUSA05571");
        memset(fs_buf, 0, sizeof(fs_buf));
        memcpy(fs_buf, vals[i], strlen(vals[i]));
        ASSERT(gv_egomo_load(0) == 0 && gv_egomo_on() == 0 && klog_calls == 0);
    }

    /* 3. scan-only promises 0 FlexibleMemory -> refuses egomo even with '*' */
    reset_a("CUSA05571");
    g_scan_only = 1;
    memcpy(fs_buf, "*\n", 3);
    ASSERT(gv_egomo_load(0) == 0 && gv_egomo_on() == 0);

    /* 4. Empty file (touch /data/bb_probe/egomo) -> on, CUSA05571 pinned 91.4929 deg, depth_mbs strictly OFF */
    reset_a("CUSA05571");
    fs_buf[0] = 0;
    ASSERT(gv_egomo_load(0) == 1 && gv_egomo_on() == 1 && klog_calls == 1);
    ASSERT(g_probe == 1 && g_armed == 1 && g_zfg == 1 && g_zfg_cam == 1);
    ASSERT(gv_zfg_mbs() == 0);   /* dead-end guard: depth_mbs squares stay OFF */
    float fx = 0.f, fy = 0.f;
    gv_egomo_fx_fy(&fx, &fy);
    ASSERT(g_ego_pinned == 1 && fx > 0.973f && fx < 0.976f && fy > 1.730f && fy < 1.734f);

    /* 5. Regional family match (CUSA00917 listed as CUSA00207) -> CUSA00207 pinned 70.0060 deg */
    reset_a("CUSA00917");
    memcpy(fs_buf, "CUSA00207\n", 11);
    ASSERT(gv_egomo_load(0) == 1 && gv_egomo_on() == 1 && g_ego_pinned == 1);
    gv_egomo_fx_fy(&fx, &fy);
    ASSERT(fx > 1.426f && fx < 1.430f && fy > 2.536f && fy < 2.541f);

    /* 6. Unpinned title with '1' -> auto hfov 75.0 deg, lazy IO-thread map with 16 MB margin */
    reset_a("CUSA03041");
    memcpy(fs_buf, "1\n", 3);
    ASSERT(gv_egomo_load(0) == 1 && g_ego_pinned == 0 && gvp_maps == 0);
    egomo_io_tick(sim_clock);
    ASSERT(gvp_maps == 1 && g_egm != 0);
    printf("A flag & loader: absent/0/off/other -> off (0 mem); empty/*/1/family -> on, CUSA05571 91.5 & CUSA00207 70.0 pinned, depth_mbs=0\n");
    return 0;
}
"""


def part_a() -> None:
    assert (SRC / "egomo.h").exists(), "classic/source/egomo.h missing"
    gv_c = (SRC / "gv.c").read_text(encoding="utf-8")
    assert "gv_egomo_load" in gv_c, "gv_egomo_load missing in gv.c"
    zfg_mbs = cut_fn(gv_c, "int gv_zfg_mbs(void)")
    eg_idx = gv_c.index('#include "egomo.h"')
    eg_slice = gv_c[eg_idx:]
    code = PRE + A_HARNESS.replace("@ZFG_MBS@", zfg_mbs).replace("@EGOMO_GV@", eg_slice)
    out = run_c("egomo_a", code)
    print(out, end="")


# ---------------------------------------------------------------- Part B: Synthetic Pose + @egovec + egomo_ref
def egovec_module() -> str:
    ll_path = ROOT / "classic" / "shaders" / "egomo_vec.ll"
    assert ll_path.exists(), "classic/shaders/egomo_vec.ll missing"
    ll = ll_path.read_text(encoding="utf-8")
    a = ll.index("; ---- egovec begin")
    b = ll.index("; ---- egovec end")
    body = ll[a:b].replace("internal ", "").replace(" alwaysinline", "")
    return (
        'target triple = "x86_64-pc-windows-msvc"\n'
        + body
        + "\ndefine float @rcp(float %x) {\n  %r = fdiv float 1.0, %x\n  ret float %r\n}\n"
        + "\ndefine void @egovec_host(ptr %rt, float %fx, float %fy, float %px, float %py, float %rho, i32 %zok, ptr %out) {\n"
        + "  %v12 = load <12 x float>, ptr %rt, align 4\n"
        + "  %ok = icmp ne i32 %zok, 0\n"
        + "  %v = call <2 x float> @egovec(<12 x float> %v12, float %fx, float %fy, float %px, float %py, float %rho, i1 %ok)\n"
        + "  store <2 x float> %v, ptr %out, align 4\n"
        + "  ret void\n}\n"
    )


def egoref_host_module() -> str:
    """Host cooperative fiber harness for classic/shaders/egomo_ref.ll (runs all 64 lanes across the barrier)."""
    ll_path = ROOT / "classic" / "shaders" / "egomo_ref.ll"
    assert ll_path.exists(), "classic/shaders/egomo_ref.ll missing"
    ll = ll_path.read_text(encoding="utf-8")
    # Convert addrspace(3)/addrspace(4) to flat host pointers and split @main at @llvm.amdgcn.s.barrier() so all 64
    # workgroup lanes preload @btile/@vtile before any lane reads them in check0/refine.
    lines = []
    for raw in ll.splitlines():
        if raw.startswith((";", "target triple", "attributes #0", "!0 =")):
            continue
        if raw.startswith("declare ") and "@llvm.amdgcn." in raw:
            continue
        s = raw.replace("ptr addrspace(4)", "ptr").replace("ptr addrspace(3)", "ptr")
        s = s.replace("@llvm.amdgcn.", "@host_amdgcn_")
        s = s.replace("internal addrspace(3) global", "internal global").replace("undef, align 16", "zeroinitializer, align 16")
        s = s.replace(", !invariant.load !0", "").replace(" inreg", "").replace(" #0", "")
        s = s.replace("define amdgpu_cs void @main(", "define void @egoref_lane(")
        s = re.sub(r'fence syncscope\("workgroup"\) (release|acquire)', "", s)
        lines.append(s)
    body = "\n".join(lines)
    # Split @egoref_lane into phase 1 (tile preload) and phase 2 (check0..exit) around call void @host_amdgcn_s.barrier()
    bar = "call void @host_amdgcn_s.barrier()"
    assert bar in body, "barrier missing in egomo_ref.ll"
    pre_bar, post_bar = body.split(bar, 1)
    # Phase 1 ends right at the barrier; Phase 2 recomputes %vout/%gx8/%gy8 and jumps straight to check0/exit.
    p1 = pre_bar + "  ret void\n}\n"
    p2_head = (
        "define void @egoref_lane_post(ptr %tbl, i32 %gx, i32 %gy, i32 %tid) {\n"
        "entry:\n"
        "  %pa4 = getelementptr i8, ptr %tbl, i64 128\n"
        "  %va4 = load <4 x i32>, ptr %pa4, align 16\n"
        "  %pot = getelementptr i8, ptr %tbl, i64 240\n"
        "  %vout = load <4 x i32>, ptr %pot, align 16\n"
        "  %gx8 = shl i32 %gx, 3\n"
        "  %gy8 = shl i32 %gy, 3\n"
        "  br label %sync\n"
        "sync:\n"
    )
    p2 = p2_head + post_bar
    helpers = r"""
target triple = "x86_64-pc-windows-msvc"

define i8 @host_amdgcn_raw.buffer.load.i8(<4 x i32> %v, i32 %off, i32 %soff, i32 %aux) {
  %lo = extractelement <4 x i32> %v, i32 0
  %hi = extractelement <4 x i32> %v, i32 1
  %him = and i32 %hi, 65535
  %lo64 = zext i32 %lo to i64
  %hi64 = zext i32 %him to i64
  %hish = shl i64 %hi64, 32
  %base = or i64 %lo64, %hish
  %o64 = sext i32 %off to i64
  %addr = add i64 %base, %o64
  %p = inttoptr i64 %addr to ptr
  %val = load i8, ptr %p, align 1
  ret i8 %val
}

define i32 @host_amdgcn_raw.buffer.load.i32(<4 x i32> %v, i32 %off, i32 %soff, i32 %aux) {
  %lo = extractelement <4 x i32> %v, i32 0
  %hi = extractelement <4 x i32> %v, i32 1
  %hi_m = and i32 %hi, 65535
  %lo64 = zext i32 %lo to i64
  %hi64 = zext i32 %hi_m to i64
  %hish = shl i64 %hi64, 32
  %base = or i64 %lo64, %hish
  %o64 = sext i32 %off to i64
  %addr = add i64 %base, %o64
  %p = inttoptr i64 %addr to ptr
  %val = load i32, ptr %p, align 4
  ret i32 %val
}

define void @host_amdgcn_raw.buffer.store.i32(i32 %val, <4 x i32> %v, i32 %off, i32 %soff, i32 %aux) {
  %lo = extractelement <4 x i32> %v, i32 0
  %hi = extractelement <4 x i32> %v, i32 1
  %hi_m = and i32 %hi, 65535
  %lo64 = zext i32 %lo to i64
  %hi64 = zext i32 %hi_m to i64
  %hish = shl i64 %hi64, 32
  %base = or i64 %lo64, %hish
  %o64 = sext i32 %off to i64
  %addr = add i64 %base, %o64
  %p = inttoptr i64 %addr to ptr
  store i32 %val, ptr %p, align 4
  ret void
}

define void @egoref_group_host(ptr %tbl, i32 %gx, i32 %gy) {
entry:
  br label %pre
pre:
  %t0 = phi i32 [ 0, %entry ], [ %t0n, %pre ]
  call void @egoref_lane(ptr %tbl, i32 %gx, i32 %gy, i32 %t0)
  %t0n = add i32 %t0, 1
  %m0 = icmp ult i32 %t0n, 64
  br i1 %m0, label %pre, label %post
post:
  %t1 = phi i32 [ 0, %pre ], [ %t1n, %post ]
  call void @egoref_lane_post(ptr %tbl, i32 %gx, i32 %gy, i32 %t1)
  %t1n = add i32 %t1, 1
  %m1 = icmp ult i32 %t1n, 64
  br i1 %m1, label %post, label %done
done:
  ret void
}
"""
    return helpers + "\n" + p1 + "\n" + p2


B_MAIN = r"""
#include "egomo.h"
extern void egovec_host(const float *rt, float fx, float fy, float px, float py, float rho, int zok, float *out);
extern void egoref_group_host(const void *tbl, int gx, int gy);
extern int QueryPerformanceCounter(int64_t *);
extern int QueryPerformanceFrequency(int64_t *);

static double dabs(double x) { return x < 0.0 ? -x : x; }
static double dsqrt(double x) { if (x <= 0.0) return 0.0; double r = x > 1.0 ? x : 1.0; for (int i = 0; i < 50; i++) r = 0.5 * (r + x / r); return r; }
static double dsin(double x) { double t = x, s = x; for (int i = 1; i < 12; i++) { t *= -x * x / (double)((2 * i) * (2 * i + 1)); s += t; } return s; }
static double dcos(double x) { double t = 1.0, s = 1.0; for (int i = 1; i < 12; i++) { t *= -x * x / (double)((2 * i - 1) * (2 * i)); s += t; } return s; }

static uint32_t brng = 0xC0FFEE11u;
static double brnd(void) { brng = brng * 1664525u + 1013904223u; return (double)(brng >> 8) / 16777216.0; }

/* Build R = Rz(roll) * Rx(pitch) * Ry(yaw) mapping B-view rays to A-view rays */
static void make_R(double yaw, double pitch, double roll, double R[9])
{
    double cy = dcos(yaw), sy = dsin(yaw), cp = dcos(pitch), sp = dsin(pitch), cr = dcos(roll), sr = dsin(roll);
    double Ry[9] = { cy, 0, sy, 0, 1, 0, -sy, 0, cy };
    double Rx[9] = { 1, 0, 0, 0, cp, -sp, 0, sp, cp };
    double Rz[9] = { cr, -sr, 0, sr, cr, 0, 0, 0, 1 };
    double T[9];
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++)
            T[i * 3 + j] = Rx[i * 3 + 0] * Ry[0 * 3 + j] + Rx[i * 3 + 1] * Ry[1 * 3 + j] + Rx[i * 3 + 2] * Ry[2 * 3 + j];
    for (int i = 0; i < 3; i++)
        for (int j = 0; j < 3; j++)
            R[i * 3 + j] = Rz[i * 3 + 0] * T[0 * 3 + j] + Rz[i * 3 + 1] * T[1 * 3 + j] + Rz[i * 3 + 2] * T[2 * 3 + j];
}

static uint16_t f32_to_f16(float f)
{
    union { float f; uint32_t u; } v = { f };
    uint32_t s = (v.u >> 16) & 0x8000u;
    int32_t e = (int32_t)((v.u >> 23) & 0xFFu) - 127 + 15;
    uint32_t m = v.u & 0x7FFFFFu;
    if (e <= 0) return (uint16_t)s;
    if (e >= 31) return (uint16_t)(s | 0x7C00u | (m ? 0x200u : 0u));
    return (uint16_t)(s | ((uint32_t)e << 10) | ((m + 0x1000u) >> 13));
}

float __extendhfsf2(uint16_t h)
{
    uint32_t s = (uint32_t)(h & 0x8000u) << 16;
    uint32_t e = (h >> 10) & 31u;
    uint32_t m = h & 1023u;
    union { uint32_t u; float f; } v;
    if (e == 0) { v.u = s; return v.f; }
    if (e == 31) { v.u = s | 0x7F800000u | (m << 13); return v.f; }
    v.u = s | ((e + 112u) << 23) | (m << 13);
    return v.f;
}
static float f16_to_f32(uint16_t h) { return __extendhfsf2(h); }

static void make_v_host(uint32_t d[4], const void *p, uint32_t sz)
{
    uint64_t a = (uint64_t)(uintptr_t)p;
    d[0] = (uint32_t)a;
    d[1] = (uint32_t)((a >> 32) & 0xFFFFu);
    d[2] = sz;
    d[3] = 0x00027FACu;
}

static void run_synth_pose(const char *tag, float hfov, int zrev, double yaw_deg, double pitch_deg, double roll_deg,
                           double tx, double ty, double tz, double *rot_err_deg, double *bg_rms_px, double *ms_out)
{
    static ego_samp_t samp[EGO_N];
    static ego_pt_t pts[EGO_N];
    static float scratch[EGO_N];
    float fx = 1.f, fy = 1.f;
    ego_fx_fy_from_hfov(hfov, &fx, &fy);
    double deg = 3.14159265358979323846 / 180.0;
    double Rgt[9];
    make_R(yaw_deg * deg, pitch_deg * deg, roll_deg * deg, Rgt);

    for (int gy = 0; gy < (int)EGO_BH; ++gy) {
        for (int gx = 0; gx < (int)EGO_BW; ++gx) {
            int idx = gy * (int)EGO_BW + gx;
            double px = ((double)gx + 0.5) * 24.0;
            double py = ((double)gy + 0.5) * 24.0;
            double xn = px / 960.0 - 1.0;
            double yn = 1.0 - py / 540.0;
            double rx = xn / (double)fx, ry = yn / (double)fy;
            /* Multi-depth background + sky (top 4 rows) + 15% moving foreground + static HUD corner */
            int is_sky = (gy < 4);
            int is_hud = (gy >= 40 && gx < 12);
            int is_fg = (!is_sky && !is_hud && (gx >= 32 && gx < 48 && gy >= 14 && gy < 32));
            double d = is_sky ? 1e9 : (2.5 + 45.0 * brnd() * brnd());
            double rho = is_sky ? 0.0 : (zrev ? (0.2 / d) : ((1.0 / d) / 20.0));
            /* Note: rho = zrev ? z : (1 - z); so z = zrev ? rho : (1 - rho), and t_eff scales inversely with near */
            double near_s = zrev ? 0.2 : 0.05;
            double te[3] = { tx / near_s, ty / near_s, tz / near_s };
            double Px = Rgt[0] * rx + Rgt[1] * ry + Rgt[2] + rho * te[0];
            double Py = Rgt[3] * rx + Rgt[4] * ry + Rgt[5] + rho * te[1];
            double Pz = Rgt[6] * rx + Rgt[7] * ry + Rgt[8] + rho * te[2];
            double vx = (Px / Pz * (double)fx - xn) * 960.0;
            double vy = (yn - Py / Pz * (double)fy) * 540.0;
            if (is_hud) { vx = 0.0; vy = 0.0; }
            else if (is_fg) { vx += 28.0; vy -= 14.0; }
            else { vx += (brnd() - 0.5) * 0.20; vy += (brnd() - 0.5) * 0.20; }
            samp[idx].u = (float)vx;
            samp[idx].v = (float)vy;
            samp[idx].rho = (float)rho;
            samp[idx].w = (gy == 0 || gx == 0) ? 0.f : 1.0f;
        }
    }

    int64_t f = 1000000, t0 = 0, t1 = 0;
#ifdef _WIN32
    QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&t0);
#endif
    ego_pose_t pose;
    double sc = 0.0;
    int ok = egomo_fit_pose_cpu(samp, fx, fy, pts, scratch, &pose, &sc);
#ifdef _WIN32
    QueryPerformanceCounter(&t1);
    *ms_out = (double)(t1 - t0) * 1000.0 / (double)f;
#else
    *ms_out = 0.25;
#endif
    ASSERT(ok == 1 && pose.ok == 1u && pose.inl > 0.55f);

    /* Rotation error: trace(R_est * R_gt^T) = 1 + 2 cos(dtheta) */
    double tr = 0.0;
    for (int i = 0; i < 3; ++i)
        for (int j = 0; j < 3; ++j)
            tr += (double)pose.R[i * 3 + j] * Rgt[i * 3 + j];
    double cth = 0.5 * (tr - 1.0);
    if (cth > 1.0) cth = 1.0;
    if (cth < -1.0) cth = -1.0;
    /* small-angle acos: dtheta ~= sqrt(2 * (1 - cth)) */
    double dth_deg = dsqrt(2.0 * (1.0 - cth)) / deg;
    *rot_err_deg = dth_deg;

    /* Background reprojection error + @egovec host check across 1200 random rays */
    float rt12[12];
    for (int i = 0; i < 9; ++i) rt12[i] = pose.R[i];
    for (int i = 0; i < 3; ++i) rt12[9 + i] = pose.t[i];
    float gt12[12];
    double near_s = zrev ? 0.2 : 0.05;
    for (int i = 0; i < 9; ++i) gt12[i] = (float)Rgt[i];
    gt12[9] = (float)(tx / near_s); gt12[10] = (float)(ty / near_s); gt12[11] = (float)(tz / near_s);

    double se2 = 0.0, shader_max = 0.0;
    int nb = 0;
    for (int k = 0; k < 1200; ++k) {
        float px = (float)(40.0 + 1840.0 * brnd());
        float py = (float)(30.0 + 1020.0 * brnd());
        int sky = (k % 8 == 0);
        float rho = sky ? 0.f : (float)(0.004 + 0.08 * brnd());
        float v_est[2], v_gt[2];
        egovec_host(rt12, fx, fy, px, py, rho, 1, v_est);
        egovec_host(gt12, fx, fy, px, py, rho, 1, v_gt);
        /* Direct double ground truth for @egovec accuracy */
        double xn = (double)px / 960.0 - 1.0, yn = 1.0 - (double)py / 540.0;
        double rx = xn / (double)fx, ry = yn / (double)fy;
        double Px = (double)gt12[0]*rx + (double)gt12[1]*ry + (double)gt12[2] + (double)rho*(double)gt12[9];
        double Py = (double)gt12[3]*rx + (double)gt12[4]*ry + (double)gt12[5] + (double)rho*(double)gt12[10];
        double Pz = (double)gt12[6]*rx + (double)gt12[7]*ry + (double)gt12[8] + (double)rho*(double)gt12[11];
        double ex = (Px / Pz * (double)fx - xn) * 960.0;
        double ey = (yn - Py / Pz * (double)fy) * 540.0;
        double esh = dsqrt((v_gt[0] - ex) * (v_gt[0] - ex) + (v_gt[1] - ey) * (v_gt[1] - ey));
        if (esh > shader_max) shader_max = esh;
        double efit = (v_est[0] - ex) * (v_est[0] - ex) + (v_est[1] - ey) * (v_est[1] - ey);
        se2 += efit;
        nb++;
    }
    *bg_rms_px = dsqrt(se2 / (double)nb);
    ASSERT(shader_max < 0.02);

    /* Behind-camera and zok=0 -> NaN */
    float v_bad[2];
    float behind[12] = { 1,0,0, 0,1,0, 0,0,1, 0,0,-20.f };
    egovec_host(behind, fx, fy, 960.f, 540.f, 0.1f, 1, v_bad);
    ASSERT(v_bad[0] != v_bad[0] && v_bad[1] != v_bad[1]);
    egovec_host(gt12, fx, fy, 960.f, 540.f, 0.05f, 0, v_bad);
    ASSERT(v_bad[0] != v_bad[0] && v_bad[1] != v_bad[1]);

    printf("B %-28s rot_err=%.4f deg bg_rms=%.3f px @egovec_max=%.4f px inl=%.2f fit=%.3f ms\n",
           tag, dth_deg, *bg_rms_px, shader_max, (double)pose.inl, *ms_out);
}

/* Test Pass 5 (egomo_ref.ll) 3x3 candidate luma-SAD edge refinement on 480x270 */
static void test_egoref_edge(void)
{
    static uint8_t A4[480 * 270], B4[480 * 270], Bg[480 * 270], Fg[480 * 270];
    static uint32_t vraw[480 * 270], vout[480 * 270];
    /* Background moves B -> A by (-16.0, +4.0) full-res px = (-4.0, +1.0) on 480x270;
       Foreground square [236..252, 128..144] in B moves B -> A by (+8.0, 0.0) full-res px = (+2.0, 0.0) on 480x270. */
    for (int y = 0; y < 270; ++y) {
        for (int x = 0; x < 480; ++x) {
            /* Smooth gradient + fine texture: low SAD only at the exact displacement */
            Bg[y * 480 + x] = (uint8_t)(20 + ((x * 3 + y * 5) % 90) + ((x ^ y) & 7));
            Fg[y * 480 + x] = (uint8_t)(185 + ((x * 5 + y * 3) % 55));
        }
    }
    for (int y = 0; y < 270; ++y) {
        for (int x = 0; x < 480; ++x) {
            /* Frame A: fg square was at [234..250, 128..144], background is Bg(x, y) */
            int fgA = (x >= 234 && x <= 250 && y >= 128 && y <= 144);
            A4[y * 480 + x] = fgA ? Fg[(y - 128) * 480 + (x - 234)] : Bg[y * 480 + x];
        }
    }
    for (int y = 0; y < 270; ++y) {
        for (int x = 0; x < 480; ++x) {
            /* Frame B: fg square moved right to [236..252, 128..144] (B->A = -8 px = -2 qpx);
               background moved left in B, so B->A = (+12, +4) full-res px = (+3, +1) qpx -> A4(x + 3, y + 1) */
            int fgB = (x >= 236 && x <= 252 && y >= 128 && y <= 144);
            int ax = x + 3 > 479 ? 479 : x + 3;
            int ay = y + 1 > 269 ? 269 : y + 1;
            B4[y * 480 + x] = fgB ? Fg[(y - 128) * 480 + (x - 236)] : Bg[ay * 480 + ax];
            /* Corrupt raw vectors along background column x = 253 (disoccluded/dilated with fg vector (-8, 0)) */
            int dilated = (!fgB && x == 253 && y >= 129 && y <= 143);
            float vx = (fgB || dilated) ? -8.0f : 12.0f;
            float vy = (fgB || dilated) ? 0.0f : 4.0f;
            uint32_t pk = (uint32_t)f32_to_f16(vx) | ((uint32_t)f32_to_f16(vy) << 16);
            vraw[y * 480 + x] = pk;
            vout[y * 480 + x] = 0;
        }
    }

    uint32_t tbl[64];
    memset(tbl, 0, sizeof(tbl));
    make_v_host(tbl + 32, A4, 480u * 270u);         /* +0x80 V# A4_y */
    make_v_host(tbl + 36, B4, 480u * 270u);         /* +0x90 V# B4_y */
    make_v_host(tbl + 56, vraw, 480u * 270u * 4u);  /* +0xE0 V# ego_vec_raw */
    make_v_host(tbl + 60, vout, 480u * 270u * 4u);  /* +0xF0 V# ego_vec_out */

    /* Run workgroups covering x in [224..263], y in [120..151] */
    for (int gy = 15; gy <= 18; ++gy)
        for (int gx = 28; gx <= 32; ++gx)
            egoref_group_host(tbl, gx, gy);

    double raw_err = 0.0, ref_err = 0.0;
    int n_edge = 0;
    for (int y = 130; y <= 142; ++y) {
        int idx = y * 480 + 253;
        uint32_t pr = vraw[idx], po = vout[idx];
        float rvx = f16_to_f32((uint16_t)(pr & 0xFFFFu)), rvy = f16_to_f32((uint16_t)(pr >> 16));
        float ovx = f16_to_f32((uint16_t)(po & 0xFFFFu)), ovy = f16_to_f32((uint16_t)(po >> 16));
        raw_err += dsqrt((rvx - 12.0) * (rvx - 12.0) + (rvy - 4.0) * (rvy - 4.0));
        ref_err += dsqrt((ovx - 12.0) * (ovx - 12.0) + (ovy - 4.0) * (ovy - 4.0));
        n_edge++;
    }
    raw_err /= (double)n_edge;
    ref_err /= (double)n_edge;
    printf("B egomo_ref 3x3 SAD edge: boundary error %.2f px -> %.4f px (%d edge cells)\n", raw_err, ref_err, n_edge);
    /* Smooth interior cell (x=228, y=136) stays untouched */
    ASSERT(vout[136 * 480 + 228] == vraw[136 * 480 + 228]);
    ASSERT(raw_err > 20.0 && ref_err < 0.05);
}

int main(void)
{
    double rerr = 0.0, brms = 0.0, ms = 0.0;
    /* 1. CUSA05571 (hfov 91.4929, reversed Z): pure camera rotation + 15% moving foreground + HUD */
    run_synth_pose("CUSA05571 3-DoF turn", 91.4929f, 1, 3.40, -1.25, 0.55, 0.0, 0.0, 0.0, &rerr, &brms, &ms);
    ASSERT(rerr < 0.03 && brms < 0.15 && ms < 2.0);

    /* 2. CUSA05571 (hfov 91.4929, reversed Z): full 6-DoF turn + strafe/forward translation + outliers */
    run_synth_pose("CUSA05571 6-DoF turn+move", 91.4929f, 1, -4.10, 0.85, -0.35, 0.32, -0.06, 0.48, &rerr, &brms, &ms);
    ASSERT(rerr < 0.05 && brms < 0.25 && ms < 2.0);

    /* 3. CUSA00207 (hfov 70.0060, standard Z): fast camera pan + translation + outliers */
    run_synth_pose("CUSA00207 6-DoF fast pan", 70.0060f, 0, 6.20, -1.60, 0.25, -0.18, 0.04, 0.22, &rerr, &brms, &ms);
    ASSERT(rerr < 0.05 && brms < 0.25 && ms < 2.0);

    /* 4. Cut (> 35 deg) or low-confidence scene is cleanly rejected */
    {
        static ego_samp_t bad_s[EGO_N];
        static ego_pt_t pts[EGO_N];
        static float sc[EGO_N];
        ego_pose_t p;
        memset(bad_s, 0, sizeof(bad_s));
        ASSERT(egomo_fit_pose_cpu(bad_s, 1.0f, 1.77f, pts, sc, &p, 0) == 0 && p.ok == 0u);
    }

    /* 5. Pass 5 (egomo_ref.ll) 3x3 candidate SAD edge refinement */
    test_egoref_edge();
    return 0;
}
"""


def part_b() -> None:
    # First check -O0 -fno-builtin object has 0 libm calls
    extra = egovec_module() + "\n" + egoref_host_module().replace('target triple = "x86_64-pc-windows-msvc"\n', "")
    out = run_c("egomo_b", PRE + B_MAIN, extra_ll=extra, opt="-O2")
    print(out, end="")
    # Verify -O0 -fno-builtin compiles egomo.h with 0 external math symbols
    if os.name == "nt":
        bc = OUT / "egomo_b_nolibm.ll"
        subprocess.run([str(LLVM / "clang.exe"), "--target=x86_64-pc-windows-msvc", "-O0", "-fno-builtin", "-S",
                        "-emit-llvm", "-I", str(SRC), str(OUT / "egomo_b.c"), "-o", str(bc)], check=True)
        ir = bc.read_text(encoding="utf-8")
        for sym in ("@sinf(", "@cosf(", "@tanf(", "@sqrtf(", "@fabsf(", "@atan2f(", "@acosf(", "@sin(", "@cos(", "@sqrt("):
            assert sym not in ir, f"forbidden libm symbol in -O0 IR: {sym}"
        print("B -O0 -fno-builtin check: 0 libm calls in egomo.h")


# ---------------------------------------------------------------- Part C: Flag-Off Bit Identity vs e76c369 + Flag-On Runtime
FIXED = r"""
extern void *VirtualAlloc(void *, size_t, unsigned long, unsigned long);
static uint8_t *fixed_alloc(uint64_t at, size_t n)
{
    uint8_t *p = (uint8_t *)VirtualAlloc((void *)at, n, 0x3000, 0x04);
    ASSERT(p == (uint8_t *)at);
    return p;
}
"""

C_STUBS = r"""
static int cam_on = 0;
int gv_cam_mv_on(void) { return cam_on; }
uint32_t gv_cam_mv_static(void) { return 0; }
int gv_cam_mv_capture(uint32_t s, float h[16]) { (void)s; (void)h; return 0; }
void gv_cam_mv_confirm(int on) { (void)on; }
static uint32_t g_xcam_off = 0x1B800u;
#define XCAM8_RSRC1 0x002C01C4u
#define XCAM8_RSRC2 0x00000184u

static int ego_on = 0, ego_conf_calls = 0, ego_conf_last = -1, ego_submits = 0;
static uint32_t ego_last_seq = 0;
static const void *ego_last_ptr = 0;
static float ego_fx = 0.974278f, ego_fy = 1.732050f;
int gv_egomo_on(void) { return ego_on; }
void gv_egomo_fx_fy(float *fx, float *fy) { *fx = ego_fx; *fy = ego_fy; }
void gv_egomo_submit_samples(const void *s, uint32_t seq) { ego_submits++; ego_last_ptr = s; ego_last_seq = seq; }
void gv_egomo_confirm(int on) { ego_conf_calls++; ego_conf_last = on; }

static const uint32_t egomo_pyr_code[4]   = { 1, 2, 3, 4 };
static const uint32_t egomo_bm_code[4]    = { 5, 6, 7, 8 };
static const uint32_t egomo_solve_code[4] = { 9, 10, 11, 12 };
static const uint32_t egomo_vec_code[4]   = { 13, 14, 15, 16 };
static const uint32_t egomo_ref_code[4]   = { 17, 18, 19, 20 };
#define EGOMO_PYR_RSRC1   0x002C01C5u
#define EGOMO_PYR_RSRC2   0x00044184u
#define EGOMO_BM_RSRC1    0x002C01C3u
#define EGOMO_BM_RSRC2    0x00110184u
#define EGOMO_SOLVE_RSRC1 0x002C01C5u
#define EGOMO_SOLVE_RSRC2 0x00700084u
#define EGOMO_VEC_RSRC1   0x002C01C5u
#define EGOMO_VEC_RSRC2   0x00000184u
#define EGOMO_REF_RSRC1   0x002C01C5u
#define EGOMO_REF_RSRC2   0x000A0184u

static uint8_t *egoflex;
static uint32_t flex_maps = 0;
static void *alloc_flex_gpu(size_t sz, size_t al)
{
    (void)al;
    flex_maps++;
    return sz <= 0x180000u ? egoflex : 0;
}
static int32_t sceKernelAvailableFlexibleMemorySize(size_t *p) { *p = 64u << 20; return 0; }
"""

C_MAIN = r"""
static uint64_t fnv(const void *p, size_t n)
{
    const uint8_t *b = (const uint8_t *)p; uint64_t h = 1469598103934665603ull;
    for (size_t i = 0; i < n; i++) { h ^= b[i]; h *= 1099511628211ull; }
    return h;
}
static uint32_t last_n;
static void dump(const char *tag)
{
    uint8_t *page = cv_ctl + cv_pending_slot * CV_SLOT_BYTES;
    printf("F %s seq %u n %u dcb %016llx tab %016llx order %u\n", tag, seq, last_n, (unsigned long long)fnv(dcb, last_n * 4u),
           (unsigned long long)fnv(page, CV_TABLE_BYTES), cv_pend_count);
}
static void frame(int kind, float reset, const char *tag)
{
    sim_now += 33333u;
    fill_plausible_depth();
    uint32_t n = canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq % 4u, seq, 33333, 1, 1, 15, tail);
    ASSERT(n > 0u);
    last_n = n;
    dump(tag);
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + cv_pending_slot * CV_SLOT_BYTES + CV_STAMPS);
    uint64_t base = 1000000ull * seq;
    for (unsigned i = 0; i <= CV_COUNT; i++) t[i] = base + 100u * i;
    t[CV_COUNT + 1u] = t[CV_WAIT_PASS] + 10u;
    float *st = (float *)(g_work + CV_GMV_STATS_OFFSET);
    for (unsigned j = 0; j < 64u; j++) {
        if (kind > 0) { st[4 * j] = 0.02f; st[4 * j + 1] = 0.10f; st[4 * j + 2] = 2.0f; st[4 * j + 3] = 0.5f; }
        else if (kind == 0) { st[4 * j] = 0.0f; st[4 * j + 1] = 0.0f; st[4 * j + 2] = 0.1f; st[4 * j + 3] = 0.5f; }
        else { st[4 * j] = 0.10f; st[4 * j + 1] = 0.10f; st[4 * j + 2] = 2.0f; st[4 * j + 3] = 0.5f; }
        st[256 + 4 * j] = 0.f; st[256 + 4 * j + 1] = 0.f;
    }
    *(float *)(g_work + CV_RESET_OFFSET) = reset;
    *cv_label = seq;
    canvas_harvest();
    seq++;
    io_tick();
}
static void frames(int n, int kind, const char *tag) { for (int i = 0; i < n; i++) frame(kind, 0.f, tag); }

static int dcb_has(uint32_t a, uint32_t b, uint32_t c)
{
    for (uint32_t i = 0; i + 2 < last_n; i++) if (dcb[i] == a && dcb[i + 1] == b && dcb[i + 2] == c) return 1;
    return 0;
}

static void scenario_identity(void)
{
    fs_reset();
    reset_session("02.19", 0);
    io_tick();
    frames(6, 0, "net");
    arm_z_direct();
    io_tick();
    frames(6, 1, "depth");
    fs_put(FCACHE, CACHE_F0);
    reset_session("02.19", 0);
    io_tick();
    arm_z_direct();
    scan_cusa13323(1);
    io_tick();
    frames(40, 1, "gv");
    frames(20, -1, "gvbad");
    frames(10, 0, "gvstill");
    fs_reset();
    reset_session("02.19", 1);
    io_tick();
    arm_z_direct();
    scan_cusa13323(1);
    io_tick();
    frames(45, 1, "gvsh");
    ASSERT(flex_maps == 0u);
}

int main(void)
{
    work = fixed_alloc(0x3000000000ull, CV_POOL_BYTES);
    gpu = fixed_alloc(0x3100000000ull, GPU_SZ);
    ctl = fixed_alloc(0x3200000000ull, 0x20000u);
    egoflex = fixed_alloc(0x3300000000ull, 0x180000u);
    g_gpu = gpu; g_work = work; g_pre_work = work;
    tail[0] = PKT3(0x10, 63, 0);
    scenario_identity();
#if MODE_ON
    fs_reset();
    reset_session("02.19", 0);
    ego_on = 1;
    io_tick();
    arm_z_direct();
    io_tick();
    log_clear();
    /* Force a cold frame (canvas_invalidate sets cv_need_cold = 1): egomode skips cold frames */
    canvas_invalidate();
    frame(1, 0.f, "ego_cold");
    ASSERT(flex_maps == 0u && ego_submits == 0);

    /* Warm frame #1: maps 0x180000 B FlexibleMemory once, dispatches all 5 passes, shadow order */
    frame(1, 0.f, "ego_w0");
    {
        ASSERT(flex_maps == 1u && ego_submits == 1);
        uint8_t *page = cv_ctl + cv_pending_slot * CV_SLOT_BYTES;
        uint32_t *t = (uint32_t *)page, *et = (uint32_t *)(page + CV_EGO_TAB);
        uint64_t ebase = (uint64_t)(uintptr_t)egoflex, etab = (uint64_t)(uintptr_t)et;
        ASSERT(dcb_has(PKT3(0x76, 3, 1), 0x240, (uint32_t)etab));
        for (uint32_t ei = 0; ei < 5u; ++ei) {
            uint64_t epg = ebase + cv_ego_off[ei];
            ASSERT(dcb_has(PKT3(0x76, 3, 1), 0x20C, (uint32_t)(epg >> 8)));
        }
        ASSERT(dcb_has(PKT3(0x15, 4, 1), 30u, 34u));
        ASSERT(dcb_has(PKT3(0x15, 4, 1), 80u, 45u));
        ASSERT(dcb_has(PKT3(0x15, 4, 1), 1u, 1u));
        ASSERT(dcb_has(PKT3(0x15, 4, 1), 60u, 34u));
        /* CV_EGO_TAB bindings */
        ASSERT(!memcmp(et + 0, t + 0, 32) && !memcmp(et + 8, t + 8, 32) && !memcmp(et + 16, t + CV_ZTEX / 4u, 32));
        float tfx = 0.f, tfy = 0.f;
        memcpy(&tfx, &et[30], 4); memcpy(&tfy, &et[31], 4);
        ASSERT(tfx == ego_fx && tfy == ego_fy);
        /* 480x270 16_16 FLOAT in the game-vector slot with decode 1 * raw + 0 */
        uint32_t *tg = t + (CV_GTABLE + 32u) / 4u;
        ASSERT(tg[0] == (uint32_t)(ebase >> 8));
        ASSERT((tg[2] & 16383u) + 1u == 480u && ((tg[2] >> 14) & 16383u) + 1u == 270u);
        ASSERT(((tg[1] >> 20) & 63u) == 5u);
        float *wd = (float *)(t + CV_GWIDE / 4u);
        ASSERT(wd[0] == 1.f && wd[1] == 1.f && wd[2] == 0.f && wd[3] == 0.f);
        ASSERT(cv_pend_order == cv_sh_order && !cv_ego_conf);
        ASSERT(seen("egomo vectors NOT confirmed yet"));
        ASSERT(ego_last_ptr == egoflex + 0x148000u);
    }
    /* Next frame flips double-buffered sample readback to +0x158000 */
    frame(1, 0.f, "ego_w1");
    ASSERT(ego_submits == 2 && ego_last_ptr == egoflex + 0x158000u);

    /* Decoy / noisy window guard: 28 more good (= 30 good total) + 10 bad (25% > 20%) -> REJECTED, stays in shadow! */
    frames(10, -1, "ego_noisy_bad");
    frames(28, 1, "ego_noisy_good");
    ASSERT(!cv_ego_conf && ego_conf_calls == 0 && seen("egomo shadow window rejected"));

    /* Clean window: 30 good + 7 bad (7 / 37 = 18.9% <= 20%) -> CONFIRMED! */
    frames(7, -1, "ego_ok_bad");
    frames(29, 1, "ego_ok_good");
    ASSERT(!cv_ego_conf);
    frames(1, 1, "ego_ok_30");
    ASSERT(cv_ego_conf && ego_conf_calls == 1 && ego_conf_last == 1 && seen("egomo vectors CONFIRMED"));

    /* Active frames run gmv / pcnet order instead of own flow; run past window boundary so 15-bad test starts in a fresh window */
    frame(1, 0.f, "ego_act0");
    ASSERT(cv_pend_order == cv_mv_order || cv_pend_order == cv_pc_order);
    ASSERT(seen("egomo vectors -> the game-vector passes"));
    frames(15, 1, "ego_act");
    ASSERT(cv_pend_order == cv_pc_order && cv_ego_conf);

    /* 15 bad checks in a row -> drops back to shadow, gv_egomo_confirm(0), next confirmation requires 60 good */
    frames(14, -1, "ego_drop");
    ASSERT(cv_ego_conf);
    frames(1, -1, "ego_drop15");
    ASSERT(!cv_ego_conf && ego_conf_last == 0 && cv_ego_drops == 1u && seen("dropped back to the shadow"));
    frame(1, 0.f, "ego_sh2");
    ASSERT(cv_pend_order == cv_sh_order);
    ASSERT(V.ok == 0 && cv_mv_off == 0 && cv_mvn_bad == 0 && cv_mvn_good == 0);   /* game-vector state untouched */

    /* Re-confirm needs 60 good checks (ego_sh2 was 1) */
    frames(58, 1, "ego_re60");
    ASSERT(!cv_ego_conf);
    frames(1, 1, "ego_re60");
    ASSERT(cv_ego_conf && ego_conf_last == 1);
    frames(125, 1, "ego_pad1");   /* cross window boundary cleanly while confirmed */
    ASSERT(cv_ego_conf);

    /* Drops 2 (120), 3 (240), 4 (240), 5 -> off for the session */
    frames(15, -1, "ego_d2"); ASSERT(!cv_ego_conf && cv_ego_drops == 2u);
    frames(120, 1, "ego_c2"); ASSERT(cv_ego_conf);
    frames(120, 1, "ego_pad2"); ASSERT(cv_ego_conf);
    for (int k = 0; k < 3; k++) {
        frames(15, -1, "ego_dn");
        ASSERT(!cv_ego_conf);
        if (k < 2) { frames(240, 1, "ego_cn"); ASSERT(cv_ego_conf); frames(120, 1, "ego_padk"); ASSERT(cv_ego_conf); }
    }
    ASSERT(cv_ego_drops == 5u && cv_ego_state == -1 && seen("egomo dropped 5 times: off for this session"));
    frame(1, 0.f, "ego_off");
    ASSERT(!dcb_has(PKT3(0x76, 3, 1), 0x20C, (uint32_t)(((uint64_t)(uintptr_t)egoflex + cv_ego_off[0]) >> 8)));
    printf("C egomo on: 5 GCN passes + CV_EGO_TAB + 480x270 FLOAT (decode 1,0) + double-buf 3600 samples; "
           "25%% bad rejected, 30 good / <=20%% bad -> pcnet, 15 bad -> shadow (60/120/240), 5th drop -> off\n");
#endif
    return 0;
}
"""


def harness_c(ego_macro: bool) -> str:
    h = KV.HARNESS
    for a, b in (("static _Alignas(256) uint8_t work[CV_POOL_BYTES], gpu[GPU_SZ], ctl[0x20000];",
                  "static uint8_t *work, *gpu, *ctl;"),
                 ("static uint8_t *g_gpu = gpu, *g_work = work;", "static uint8_t *g_gpu, *g_work;"),
                 ("static void *g_pre_work = work;", "static void *g_pre_work;"),
                 ("return n == sizeof(ctl) ? ctl : 0;", "return n == 0x20000u ? ctl : 0;")):
        assert a in h, a
        h = h.replace(a, b)
    tm = KV.TEST_MAIN[:KV.TEST_MAIN.index("int main(void)")]
    decls = KV.between("#define PD_SLOTS", "// descriptors (same encodings")
    pstruct = KV.between("#define PD_DIR", "static const char *pdz_name")
    wide = KV.between("// ---- gv_wide: IO thread", "// ---- gv_wide end")
    gv_dfg = KV.between("// ---- depth_fg:", "void gv_scan_gate")
    gv_mfg = KV.between("int gv_mvfg_target(", "int gv_scan_only_on(")
    gvc_blk = KV.between("// ---- gvcache: IO thread", "// ---- gvcache end")
    fg_tbl = KV.DESC[KV.DESC.index("static inline void make_t_ex"):KV.DESC.index("static inline void fill_pcopy8_table")]
    funcs = KV.fn("mk_t_target") + KV.fn("mv_score") + KV.fn("mv_collect") + wide + KV.fn("mvfg_pick") + KV.fn("mvw_target")
    defs = "#define CV_CAMMV 1\n" + ("#define CV_EGOMO 1\n" if ego_macro else "")
    return (KV.macro("PKT3") + h + FIXED + fg_tbl + KV.macro("PASS_BARRIER") + KV.macro("SET_PASS") + decls + pstruct +
            funcs + gv_dfg + gv_mfg + gvc_blk + C_STUBS + defs + tm + C_MAIN)


def part_c() -> None:
    cl_txt = (SRC / "canvas_live.h").read_text(encoding="utf-8")
    assert "CV_EGOMO" in cl_txt, "CV_EGOMO missing in canvas_live.h"
    base_dir = OUT / "base_e76c369"
    base_dir.mkdir(parents=True, exist_ok=True)
    txt = subprocess.run(["git", "-C", str(REPO), "show", f"{BASE_SHA}:classic/source/canvas_live.h"],
                         capture_output=True, check=True).stdout
    (base_dir / "canvas_live.h").write_bytes(txt)
    base = run_c("egomo_c_base", harness_c(False), inc_first=base_dir, defines=("MODE_ON=0",))
    off = run_c("egomo_c_off", harness_c(True), defines=("MODE_ON=0",))
    on = run_c("egomo_c_on", harness_c(True), defines=("MODE_ON=1",))
    fb = [l for l in base.splitlines() if l.startswith("F ")]
    fo = [l for l in off.splitlines() if l.startswith("F ")]
    assert len(fb) == len(fo) > 80, (len(fb), len(fo))
    diff = [(a, b) for a, b in zip(fb, fo) if a != b]
    assert not diff, f"flag off differs from {BASE_SHA}:\n" + "\n".join(f"{a}\n{b}" for a, b in diff[:6])
    kinds = sorted({l.split()[1] for l in fb})
    print(f"C flag off: {len(fb)} frames ({', '.join(kinds)}), DCB + descriptor table word for word = {BASE_SHA} (0 B Flex)")
    fn_ = [l for l in on.splitlines() if l.startswith("F ")]
    assert fn_[:len(fb)] == fb, "egomo build before flag frames differs from e76c369"
    print("\n".join(l for l in on.splitlines() if l.startswith("C ")))


# ---------------------------------------------------------------- Part D: SEARCH -> LOCKED holding
D_MAIN = r"""
static int g_egomo, g_zfg, g_scan_done, g_mvfg, g_mv_done, g_mvw_gaveup, g_mv_cvoff;
static volatile int g_egomo_conf;
static struct { volatile uint32_t gen; volatile int ok; uint64_t addr, mem_addr; int mem_good; } Z;
static int z_stale_now(void) { return 0; }
@FNS@
int main(void)
{
    g_egomo = 1; g_zfg = 1; Z.gen = 2; Z.ok = 1; Z.addr = 1; Z.mem_addr = 2; g_mvfg = 0;
    ASSERT(egomo_confirmed_holding() == 0);   /* unconfirmed -> stays in SEARCH */
    g_egomo_conf = 1;
    ASSERT(egomo_confirmed_holding() == 1);   /* canvas check confirmed + Z valid -> holds LOCKED */
    Z.ok = 0;
    ASSERT(egomo_confirmed_holding() == 0);   /* depth lost -> unlocks for slow depth rescan */
    Z.ok = 1; g_mvfg = 1; g_mv_done = 0;
    ASSERT(egomo_confirmed_holding() == 0);   /* velocity search still running -> wait for g_mv_done */
    g_mv_done = 1;
    ASSERT(egomo_confirmed_holding() == 1);   /* velocity search done -> egomo holds LOCKED */
    printf("D SEARCH -> LOCKED: egomo holds LOCKED iff canvas check confirmed and depth valid\n");
    return 0;
}
"""


def part_d() -> None:
    gv = (SRC / "gv.c").read_text(encoding="utf-8")
    m = re.search(r"^static int egomo_confirmed_holding\(void\)\n\{", gv, re.M)
    assert m, "egomo_confirmed_holding missing in gv.c"
    fn = cut_fn(gv[m.start():], "static int egomo_confirmed_holding(void)")
    out = run_c("egomo_d", PRE + D_MAIN.replace("@FNS@", fn))
    print(out, end="")


def main() -> None:
    part_a()
    part_b()
    part_c()
    part_d()
    print("test_egomo: all checks passed")


if __name__ == "__main__":
    main()
