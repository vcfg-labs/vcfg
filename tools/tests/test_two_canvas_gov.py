#!/usr/bin/env python3
"""PICTURES (canvas_live.h cv_gov_lose, flag two_canvas): the budget governor counts the generated pictures the player gets.

The real canvas_build / canvas_harvest / cv_gov_* / two_canvas.h in a closed loop: a game of 30 fps with a thread of its own for the flips, one
GPU ring in order, 60 Hz with a refresh for every flip, one buffer for the generated frame. What the governor does changes what the GPU has to do,
and that changes what the governor sees. Only the GPU and the display are a model; its game's rate and its missing pairs are those of
cadence_rig.py (test_the_model). "real": the share of the game's frames that got a generated picture of their own, no copy.

A scene is a line of words: g= dev= the game's GPU time and its spread (ms), c0= c1= the canvas on tier 0 / 1, infl= frames the game keeps in
flight, a number: play so many seconds, "-": a line of numbers for what was played since the last one (play_words).
VCFG_GOV_LOOP="two=1 infl=3 g=30 tell=1 60 -" plays one by hand, with the governor's lines.
"""
import os
import pathlib
import re
import subprocess
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
os.environ.setdefault("VCFG_TEST_OUT", str(HERE.parents[1] / "build" / "tests" / "two_canvas_gov"))
sys.path.insert(0, str(HERE))
import test_gpu_governor as T  # noqa: E402

LOOP = r"""
#include <math.h>
#define VB 16683.333
#define LIMIT 33366.7
typedef struct { double done; uint32_t seq, slot, us, fence, cnt, wait; volatile uint32_t *label; float reset, moved; } Sent;
static Sent sq[8];
static uint32_t sr, sw, kf;                        /* canvases on the GPU; the game's frame */
static double ring, grid, ready, hook_was, hend[64], gdone[64], buf_free[3], mid_free, latched, stall_us;
static uint32_t inflight = 2u, depth_q = 3u, nbuf = 3u;
static double g_ms = 30, g_dev = 1, cost_ms[3] = { 5.9, 2.6, 2.6 }, copy_ms = 1.5, cpu_ms = 12, cpu_dev = 1;
static int still, own_flow;                        /* the picture stands still; a title without vectors */
static uint32_t rnd = 1u, log_n;
static uint64_t log_h = 0xcbf29ce484222325ull;       /* every line of the log so far */
static double uni(void) { rnd = rnd * 1103515245u + 12345u; return (rnd >> 16 & 0x7fffu) / 32768.0; }
static double gauss(void) { double s = 0; for (int i = 0; i < 12; i++) s += uni(); return s - 6.0; }
static double latch(double t)                      /* the next flip is on the screen: one per refresh, in order */
{
    double v = ceil(t / VB) * VB;
    if (v < latched + VB - 1.0) v = latched + VB;
    return latched = v;
}
static void through(const Sent *s)                 /* the canvas is done: its stamps, its evidence, its label */
{
    volatile uint64_t *t = (volatile uint64_t *)(cv_ctl + s->slot * CV_SLOT_BYTES + CV_STAMPS);
    uint64_t base = (uint64_t)s->done - s->us - s->fence;
    for (uint32_t i = 0; i <= s->cnt; i++) t[i] = base + (uint64_t)s->us * i / s->cnt + (i > s->wait ? s->fence : 0u);
    t[CV_COUNT + 1u] = t[s->wait] + s->fence;
    float *st = (float *)(g_work + CV_GMV_STATS_OFFSET), *r = (float *)(g_work + CV_RESET_OFFSET);
    for (unsigned j = 0; j < 64u; j++) {
        st[4 * j] = 0.02f; st[4 * j + 1] = 0.10f; st[4 * j + 2] = 2.0f; st[4 * j + 3] = gs_mv_m;
        st[512 + 4 * j + 1] = 0.10f;
    }
    r[0] = s->reset; r[1] = s->reset; r[2] = s->moved;
    memcpy(cv_ctl + s->slot * CV_SLOT_BYTES + CV_EV_OFF, r, 12u);
    memcpy(cv_ctl + s->slot * CV_SLOT_BYTES + CV_EV_STATS, st, CV_GMV_STATS_BYTES);
    *s->label = s->seq;
}
/* what became of the frames: g a real generated picture, c a copy, s none, o FG is off */
static struct { uint32_t n, g, c, s, o, tier[4], moves; double t; } sum;
static uint32_t tier_was;
static char what;
static int pictures;                               /* the governor has weighed pictures */
static void loop_frame(void)
{
    double g = g_ms * 1e3 + gauss() * g_dev * 1e3, cpu = cpu_ms * 1e3 + gauss() * cpu_dev * 1e3, s = ready;
    if (g < 500) g = 500;
    if (cpu < 300) cpu = 300;
    cpu += stall_us; stall_us = 0;
    if (kf >= depth_q && hend[(kf - depth_q) & 63u] > s) s = hend[(kf - depth_q) & 63u];
    if (kf >= inflight && gdone[(kf - inflight) & 63u] > s) s = gdone[(kf - inflight) & 63u];
    if (s < grid + LIMIT) s = grid + LIMIT;
    grid = s - (grid + LIMIT) < 1000 ? grid + LIMIT : s;
    ready = s + cpu;
    double h = ready > hook_was ? ready : hook_was; h += 400;
    uint32_t dt = (uint32_t)(h - hook_was), slot = seq & 3u;
    hook_was = h; sim_now = (uint64_t)h;
    fill_plausible_depth();
    while (sr != sw && sq[sr & 7u].done <= h) through(&sq[sr++ & 7u]);
    dcb = 0;
    uint32_t n = canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, slot, seq, dt, 1, 1, 15, tail), b = kf % nbuf;
    double e = ring > h ? ring : h;
    if (buf_free[b] > e) e = buf_free[b];
    e += g;
    double first;
    if (n) {
        const uint32_t *t = (const uint32_t *)(cv_ctl + slot * CV_SLOT_BYTES);
        Sent *q = &sq[sw++ & 7u];
        int behind = cv_next_seq == seq, copy = t[60] != 0u;
        ASSERT(sw - sr <= 2u);
        q->seq = seq; q->slot = slot; q->label = behind ? cv_next_label : cv_label;
        q->cnt = behind ? cv_next.cv_pend_count : cv_pend_count; q->wait = behind ? cv_next.cv_pend_wait : cv_pend_wait;
        q->us = (uint32_t)(1e3 * (copy || still ? copy_ms : cost_ms[behind ? cv_next.cv_pend_tier : cv_pend_tier]));
        q->fence = mid_free > e ? (uint32_t)(mid_free - e) : 0u;
        q->reset = copy ? 3.f : still ? 1.f : 0.f; q->moved = still ? 0.f : .05f;
        e += q->fence + q->us; q->done = e;
        first = latch(e); mid_free = latch(e);
        what = q->reset != 0.f ? 'c' : 'g';
    } else { first = latch(e); what = cv_gov_tier == CV_GOV_OFF ? 'o' : 's'; }
    ring = gdone[kf & 63u] = e; hend[kf & 63u] = h;
    buf_free[(kf + nbuf - 1u) % nbuf] = first;
    sum.n++; sum.t += dt; sum.g += what == 'g'; sum.c += what == 'c'; sum.s += what == 's'; sum.o += what == 'o';
    sum.tier[cv_gov_tier]++;
    if (cv_gov_tier != tier_was) { sum.moves++; tier_was = cv_gov_tier; }
    seq++; kf++;
}
static void loop_begin(int two)
{
    canvas_forget_pool();
    if (own_flow) arm_ownflow(); else arm_std_mv();
    cv_gov_reset(); cv_gov_route_id = !own_flow; cv_gov_net = own_flow ? 0u : 90u; cv_gov_vb_us = 16683u; cv_gov_n_mids = 1u; cv_gov_pair_slots = 2u; cv_gov_hold_now = 0u;
    cv_two_on = two; cv_two_free = 1; memset(&cv_tc, 0, sizeof(cv_tc)); cv_tc_tier = 0u;
    sr = sw = kf = 0u; tier_was = 0u;
    memset(hend, 0, sizeof(hend)); memset(gdone, 0, sizeof(gdone)); memset(buf_free, 0, sizeof(buf_free));
    ring = grid = ready = hook_was = latched = (double)sim_now; mid_free = 0;
    memset(&sum, 0, sizeof(sum)); log_clear();
}
static void loop_line(const char *name)
{
    printf("%s: frames %u real %.1f copies %.1f none %.1f off %.1f | own %.2f pics %.2f | tiers %u %u %u %u moves %u | behind %u full %u left %u\n", name, sum.n, 100. * sum.g / sum.n, 100. * sum.c / sum.n,
           100. * sum.s / sum.n, 100. * sum.o / sum.n, 1e6 * sum.n / sum.t, 1e6 * (sum.n + sum.g) / sum.t, sum.tier[0], sum.tier[1], sum.tier[2], sum.tier[3], sum.moves, cv_tc.sent, cv_tc.full, cv_tc.left);
    memset(&sum, 0, sizeof(sum));
}
/* the words of a scene: name=value changes the model, a number plays so many seconds, "-" starts a line of the output */
static void play_words(int n, char **w)
{
    extern double atof(const char *);
    static const struct { const char *k; double *d; } dk[] = { { "g", &g_ms }, { "dev", &g_dev }, { "c0", &cost_ms[0] }, { "c1", &cost_ms[1] }, { "copy", &copy_ms }, { "cpu", &cpu_ms }, { "cdev", &cpu_dev } };
    uint32_t line = 0u;
    int begun = 0, two = 1, tell = 0;
    pictures = 0;
    for (int i = 0; i < n; i++) {
        char *e = strchr(w[i], '=');
        if (!strcmp(w[i], "-")) { char b[16]; snprintf(b, sizeof(b), "part %u", line++); loop_line(b); continue; }
        if (e) {
            double v = atof(e + 1); size_t len = (size_t)(e - w[i]); int hit = 0;
            for (unsigned j = 0; j < sizeof(dk) / sizeof(dk[0]); j++) if (strlen(dk[j].k) == len && !strncmp(w[i], dk[j].k, len)) { *dk[j].d = v; hit = 1; }
#define IS(s) (len == sizeof(s) - 1u && !strncmp(w[i], s, len))
            if (IS("two")) { two = (int)v; hit = 1; }
            if (IS("infl")) { inflight = (uint32_t)v; hit = 1; }
            if (IS("seed")) { rnd = (uint32_t)v * 7919u; hit = 1; }
            if (IS("own")) { own_flow = (int)v; hit = 1; }
            if (IS("still")) { still = (int)v; hit = 1; }
            if (IS("stall")) { stall_us = v * 1e3; hit = 1; }
            if (IS("pin")) { cv_gov_pin = (uint32_t)v; hit = 1; }
            if (IS("depth")) { cv_gov_depth_on = (int)v; hit = 1; }
            if (IS("tell")) { tell = (int)v; hit = 1; }
            ASSERT(hit);
            continue;
        }
        if (!begun) { uint32_t p = cv_gov_pin; cv_gov_pin = 0u; loop_begin(two); cv_gov_pin = p; begun = 1; }
        double end = hook_was + 1e6 * atof(w[i]);
        while (hook_was < end) {
            char *was = logbuf + logn;
            loop_frame();
            for (char *a = was; *a; a++) { log_h = (log_h ^ (uint8_t)*a) * 0x100000001b3ull; log_n += *a == '\n'; }
            if (tell > 1) printf("%c%u%s", what, cv_gov_tier, kf % 60u ? "" : "\n");
            if (tell) for (char *a = was; (a = strstr(a, "budget governor: ")); ) { char *z = strchr(a, '\n'); if (!z) z = a + strlen(a); printf("  %7.2f s  %.*s\n", (hook_was - end) / 1e6 + atof(w[i]), (int)(z - a) - 17, a + 17); a = z; }
            pictures += strstr(was, "pictures: ") != 0;
            if (logn > sizeof(logbuf) / 2u) log_clear();
        }
    }
}
/* what is a loss and what is none: 0 a skip and the copy behind it, else what is different */
static void one(uint32_t dt) { sim_now += dt; hook_was = (double)sim_now; fill_plausible_depth(); dcb = 0; canvas_build(&dcb, B_ADDR, MID_ADDR, 1920, 8, seq & 3u, seq, dt, 1, 1, 15, tail); seq++; }
static void gone(uint32_t of, float reset, float moved)      /* the canvas of that frame is through */
{
    int nx = cv_next_seq == of;
    Sent q = { (double)sim_now, of, of & 3u, 5000u, 0u, nx ? cv_next.cv_pend_count : cv_pend_count, nx ? cv_next.cv_pend_wait : cv_pend_wait, nx ? cv_next_label : cv_label, reset, moved };
    through(&q);
}
static uint32_t case_lost(int what_is)
{
    loop_begin(1);
    for (int i = 0; i < 30; i++) { one(33367u); gone(seq - 1u, 0.f, .05f); }
    cv_two_free = 0;                                            /* one at a time: every canvas that is not through is a skip */
    ASSERT(!cv_gov_lost_n && cv_gov_tier == CV_GOV_FULL);
    if (what_is == 6) { one(33367u); gone(seq - 1u, 1.f, 0.f); }   /* the picture stands still */
    one(33367u);
    uint32_t last = seq - 1u;
    if (what_is == 1) cv_gov_busy_guard = 8u;
    if (what_is == 2) cv_gov_tier = CV_GOV_LITE;
    if (what_is == 3) cv_want_idle = 100u;
    if (what_is == 4) cv_gov_n_mids = 2u;
    if (what_is == 5) cv_gov_vb_us = 8342u;
    if (what_is == 9) cv_two_on = 0;
    if (what_is == 10) { cv_two_free = 1; cv_tc.run = 5000u; }     /* TC_LEAVE: the queue is too long */
    one(what_is == 7 ? 80000u : 33367u);                           /* the skip */
    ASSERT(cv_pending_seq == last);
    if (what_is == 8) { cv_gpu_passed += 2u; cv_gov_lost_n = 0u; one(33367u); ASSERT(!cv_gov_lost_n); }   /* its label never came */
    gone(last, 0.f, .05f);
    one(33367u);                                                /* the copy */
    ASSERT(cv_pending_seq == seq - 1u);
    gone(seq - 1u, 3.f, what_is == 6 || what_is == 11 ? 0.f : .05f); one(33367u);
    cv_want_idle = 0u;
    return cv_gov_lost_n;
}
int main(int argc, char **argv)
{
    work = fixed_alloc(0x3000000000ull, CV_POOL_BYTES);
    gpu = fixed_alloc(0x3100000000ull, GPU_SZ);
    ctl = fixed_alloc(0x3200000000ull, 0x20000u);
    egoflex = fixed_alloc(0x3300000000ull, 0x180000u);
    g_gpu = gpu; g_work = work; g_pre_work = work;
    tail[0] = PKT3(0x10, 63, 0);
    cv_gov_depth_on = 1;                           /* as in every beta: a cheap canvas that is not through is no load for the busy rule */
    if (argc > 1 && !strcmp(argv[1], "cases")) { printf("cases"); for (int i = 0; i < 12; i++) printf(" %u", case_lost(i)); printf("\n"); return 0; }
    play_words(argc - 1, argv + 1);
    printf("log %u %016llx pictures %d\n", log_n, (unsigned long long)log_h, pictures);
    return 0;
}
"""

_bc = None


def binary() -> pathlib.Path:
    global _bc
    if _bc is None:
        a = T.C_BODY.index("int main(int argc, char **argv)")
        old = "" if "cv_gov_lost_n" in (T.SRC / "canvas_live.h").read_text(encoding="utf-8") else "static uint32_t cv_gov_lost_n;\n"   # a tree without it
        T.C_BODY = T.C_BODY[:a] + old + LOOP
        _bc = T.build_bin()
    return _bc


def lli(*words) -> str:
    r = subprocess.run([str(T.LLVM / "lli.exe"), "--dlopen=msvcrt.dll", str(binary()), *words], capture_output=True, text=True, timeout=300)
    if r.returncode:
        raise AssertionError(r.stdout[-3000:] + r.stderr[-1500:])
    return r.stdout


KEYS = ("n", "real", "copies", "none", "off", "own", "pics", "t0", "t1", "t2", "t3", "moves", "behind", "full")
PART = re.compile(r"part \d+: frames (\d+) real ([\d.]+) copies ([\d.]+) none ([\d.]+) off ([\d.]+) \| own ([\d.]+) pics ([\d.]+) \| "
                  r"tiers (\d+) (\d+) (\d+) (\d+) moves (\d+) \| behind (\d+) full (\d+)")


def play(words: str) -> list:
    """The parts of a scene, one dict each: shares in %, own: the game's frames per second, pics: those and the real generated ones."""
    out = lli(*words.split())
    if "tell=" in words:
        print(out)
    log = re.search(r"^log (\d+) (\w+) pictures (\d+)", out, re.M)
    return [dict(zip(KEYS, map(float, m.groups())), log=log[2], weighed=int(log[3])) for m in PART.finditer(out)]


class TestPictures(unittest.TestCase):
    def test_what_is_lost(self):
        """A skip and the copy behind it. Not: behind a step of the tier, with a canvas of the tier before, for somebody who waits for the GPU, at x3, at 120 Hz,
        in a picture that stands still, in a stall, a label that never came, without the flag, a pair left out on purpose, a copy of the same picture."""
        #                                      loss guard tier idle x3 120 still stall label off leave same
        self.assertEqual(lli("cases").split()[1:], "2 0 0 0 0 0 0 1 0 0 0 1".split())

    def test_the_model(self):
        """The same game on cadence_rig.py, with the real pacing code: as many frames per second, as many pairs without a picture."""
        import random
        import cadence_rig as rig
        exe = rig.build()
        for two, infl, g in ((0, 2, 28), (0, 2, 32), (0, 3, 30), (1, 3, 28), (1, 3, 30), (1, 2, 26)):
            rnd = random.Random(1)
            tr = [(1e3 * max(.3, rnd.gauss(12, 1)), 1e3 * rnd.gauss(g, 1)) for _ in range(1500)]
            r = rig.run(exe, 60, tr, sub=1, depth=3, inject=120, fg_from=120, stall_at=120, stall_us=380000, mult=2, nmid=1, limit_us=33366.7, submit_own=1, c1=5900, copy=1.5, two=two, inflight=infl)
            ps = rig.pairs(r, 300, 1480)
            a, b = 100 * sum(not m for _, m in ps) / len(ps), play(f"two={two} infl={infl} g={g} pin=1 10 - 40 -")[1]
            self.assertAlmostEqual(a, b["none"], delta=5, msg=(two, infl, g))
            self.assertAlmostEqual(rig.metrics(r, 300, 1480)["fps"], b["own"], delta=.3, msg=(two, infl, g))

    def test_full_on_tier_0_only(self):
        """Tier 1 has the time: 3.3 ms less canvas. It was tier 0 for good, 46 to 69 % of the frames with a picture. The probes of tier 0 fail within a window and get rare."""
        for g in (29, 29.5, 30):
            a, b = play(f"infl=3 g={g} 10 - 50 -")
            self.assertGreater(b["real"], 95, (g, b))
            self.assertGreater(b["own"], 29.8, (g, b))
            self.assertEqual(a["off"] + b["off"], 0, g)
            c = play(f"infl=3 g={g} 600 -")[0]
            self.assertLess(c["moves"], 20, (g, c))

    def test_no_pause_for_a_full_gpu(self):
        """A game with two frames in flight: the second canvas always has its place. With two_canvas.h's old pause: 44 to 70 % at 28, 31 and 32 ms, whatever the
        governor did."""
        for g in (28, 29, 30, 31, 32, 34):
            a, b = play(f"infl=2 g={g} 10 - 50 -")
            self.assertGreater(b["real"], 97, (g, b))
            self.assertGreater(b["own"], 25, (g, b))
            self.assertGreater(b["pics"], 50, (g, b))
        self.assertGreater(play("infl=3 g=30 dev=4 cpu=16 cdev=5 300 -")[0]["real"], 78)               # 43, the parent: 30

    def test_full_on_both_tiers(self):
        """Three frames in flight, tier 1 is no answer: tier 0, asked again seldom, FG never off for it (a window without FG now and then, as ever). Also where every skip counts for the busy
        rule (gov_depth off): there FG was off for nine tenths of the time."""
        for depth in (1, 0):
            for w in ("infl=3 g=33", "infl=3 g=36"):
                a = play(f"depth={depth} {w} 300 -")[0]
                self.assertLess(a["moves"], 14, (depth, w, a))
                self.assertLess(a["off"], 2.5, (depth, w, a))
                self.assertGreater(a["t0"], .9 * a["n"], (depth, w, a))
                self.assertGreater(a["real"], 32, (depth, w, a))

    def test_low_own_frames(self):
        """LOWOWN: tier 0 makes less than 27 frames of the game, tier 1 two more, no tenth: tier 1. It was tier 0, 23.9 fps at 36 ms. Ten minutes: the probes of tier 0 fail and
        get rare, one window without FG (it was two to four). c0=5: whose load it is is known there, and KNOWN refused the trial."""
        for w in ("g=34", "g=34.5", "g=36", "g=36 dev=3", "g=36 depth=0", "g=36 own=1", "g=36 c0=5"):
            a, t0, t1 = play(f"infl=2 {w} 600 -")[0], *(play(f"infl=2 {w} pin={p} 60 -")[0]["own"] for p in (1, 2))
            self.assertGreater(t1, t0 + 1.4, w)
            self.assertGreater(a["own"], t1 - .2, (w, t0, t1, a))
            self.assertLess(a["moves"], 14, (w, a))
            self.assertLess(a["off"], .5, (w, a))
        self.assertGreater(play("infl=2 g=36 pin=1 60 -")[0]["real"], 99)                              # by the own frames alone, no picture is lost
        # over 27 the tenth decides as before
        for g in (28, 29, 30, 31):
            a = play(f"infl=2 g={g} 600 -")[0]
            self.assertGreater(a["t0"], .96 * a["n"], (g, a))
            self.assertGreater(a["own"], 27, (g, a))
        # on the line: no to and fro
        for w in ("g=31.5", "g=31.5 dev=3 seed=3", "g=31.75 dev=3"):
            self.assertLess(play(f"infl=2 {w} 600 -")[0]["moves"], 20, w)

    def test_scenes_in_turn(self):
        """Light and heavy, 20 s each, five minutes: tier 0 comes back, and goes again."""
        a = play("infl=3 " + "g=26 20 g=30.5 20 " * 8 + "-")[0]
        self.assertGreater(a["real"], 88, a)                    # the parent: 68
        self.assertGreater(a["t0"], .35 * a["n"], a)
        self.assertLess(a["moves"], 1.5 * 16, a)
        # a heavy minute, then a light one: the net is back
        b = play("infl=3 g=30 60 - g=26 70 - 20 -")[2]
        self.assertEqual((b["t0"], b["moves"]), (b["n"], 0), b)

    def test_stays_on_tier_0(self):
        """Tier 0 just fits, with the odd frame that is late, with stalls, or it loses less than a tenth of the pictures: no trial, no window without FG in five minutes."""
        stalls = " ".join(f"stall={100 + i * 137 % 500} {1 + i % 4}" for i in range(120))
        for w in ("infl=3 g=27 300 -", "infl=2 g=27.2 300 -", "infl=3 g=27 dev=2 300 -", "infl=3 g=28 300 -", f"infl=3 g=26 {stalls} -", f"infl=2 g=26 {stalls} -"):
            a = play(w)[0]
            self.assertEqual((a["t0"], a["moves"]), (a["n"], 0), (w[:30], a))

    def test_stalls_and_own_flow(self):
        stalls = " ".join(f"stall={100 + i * 137 % 500} {1 + i % 4}" for i in range(60))
        self.assertGreater(play(f"infl=3 g=30 {stalls} -")[0]["real"], 90)                             # 51
        self.assertGreater(play("own=1 infl=3 g=30 10 - 50 -")[1]["real"], 95)                         # own flow: 46

    def test_a_still_picture(self):
        """A menu over a full GPU loses nothing."""
        a = play("infl=3 g=33 still=1 60 -")[0]
        self.assertEqual((a["t0"], a["weighed"]), (a["n"], 0), a)

    def test_without_the_flag(self):
        for w in ("infl=3 g=30", "infl=2 g=30", "infl=3 g=29 dev=3"):
            self.assertEqual(play(f"two=0 {w} 120 -")[0]["weighed"], 0, w)


if __name__ == "__main__":
    if os.environ.get("VCFG_GOV_LOOP"):
        for p in play(os.environ["VCFG_GOV_LOOP"]):
            print(p)
    else:
        unittest.main()
