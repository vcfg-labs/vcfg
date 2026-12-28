#!/usr/bin/env python3
"""menu_restart.h: the game starts itself again from the menu, and only when the player asks for it.

The console of test_menu_close_save.py (a folder, a clock, a display, pad packets) with menu_restart_io behind menu_save_io,
as in io_thread. Cross on a row that wants a new start applies what is chosen and asks on the bottom line; cross once more within 8 s:
saved, the display back at 60 Hz, the log written, then one call of the system with the game's first program. No call: in another
program of the game, on any other row, with any other button, when circle, another row, another value or 8 s took the question back,
when the button is only held, while the output rate is asked about, when the settings cannot be written, while a save of the game is
open. A refusal is said and the game goes on. Broken copies fail.
(Until 2026-12-23 cross was held for two seconds instead; the owner wants a click, so the parts 2, 3 and 6 test another rule than before.)
Before the call everything is at rest (mr_rest): the message has been on three frames, nothing is generated, the display has read 60 Hz for
two seconds without a break, the game's thread stands behind its last flip and the flips are through. A display that does not come back: no
call, the game goes on. No step waits for ever, whatever does not answer.
Until the program ends no button works the menu or reaches the game (the real pad_keep.h), and what is said when it does not end is still
there when the picture is back.
"""
import pathlib
import re
import sys

HERE = pathlib.Path(__file__).resolve().parent
CS = (HERE / "test_menu_close_save.py").read_text(encoding="utf-8")
exec(compile(CS[:CS.index("\nM = [")].replace("__file__", repr(str(HERE / "test_menu_close_save.py"))).replace('"menu_close_save"\n', '"menu_restart"\n'), "test_menu_close_save.py", "exec"))
SRC = ROOT / "classic" / "source"
RESTART = (SRC / "menu_restart.h").read_text(encoding="utf-8")
OPT = (SRC / "opt_status.h").read_text(encoding="utf-8")
KEEP = (SRC / "pad_keep.h").read_text(encoding="utf-8")
CORE = KEEP[KEEP.index("#define PAD_ALIVE_US"):KEEP.index("/* end pad keep core */")]
POLL = re.search(r"^ *(if \(.*\) )?pad_menu_real\(&st\);", MAIN, re.M)[0].strip()   # what the menu's thread does with a read

a = STUBS.index("static void opt_state_now(")
STUBS = STUBS[:a] + r"""
static int g_rm = OPT_RM_OPEN, g_uc = OPT_UC_OPEN, g_boot;                   /* what the rows are; the mode of this start */
static int g_look;                                                           /* nobody has looked yet whether the running game takes a size */
static volatile int g_mr_can, g_mr_press;                                    /* as main.c, further down */
static volatile uint64_t g_mr_until;
#define ASK (!g_mr_can ? 0 : g_mr_until > g_now ? 2 : 1)
static int g_retry;                                                          /* two starts did not arrive with frame generation */
static void opt_state_now(const fg_config_t *c, OptState *s)
{
    memset(s, 0, sizeof(*s));
    s->render_mode = c->render_mode; s->rm = g_look && c->render_mode ? OPT_RM_LOOK : g_rm; s->rm_boot = g_boot; s->uncap_auto = c->uncap_auto; s->uc = g_uc; s->ask = ASK;
    s->framegen = c->framegen; s->fg_retry = g_retry; s->started = 1;
}
""" + STUBS[STUBS.index("\n", a) + 1:] + r"""
typedef struct { int size; } OrbisKernelModuleInfo;
struct proc_info { char name[40], path[64]; };
static const char *g_path = "/app0/eboot.bin";                               /* 0: the loader does not tell it */
static int g_module = 1;                                                     /* an eboot.bin among the modules */
static int rs_image(OrbisKernelModuleInfo *mi) { (void)mi; return g_module; }
static int sys_sdk_proc_info(struct proc_info *pi) { if (!g_path) return -1; memcpy(pi->path, g_path, strlen(g_path) < 64 ? strlen(g_path) + 1 : 64); return 0; }
static FILE *g_log;
static int g_wanted, g_wanted_at;                                             /* render_mode.h: told before the call; taken back after a refusal */
static int g_told;                                                           /* start_wanted.h: everything that takes the end of a start for its death; once at the press, once more after a refusal */
static void start_wanted(int on) { g_wanted = on; g_told += on; }
static int g_calls, g_answer, g_drained, g_hz_at, g_saved_at;
static int g_state = -1;                                                     /* the safe state written, and the restarts by then */
static void safe_state_write(int st) { g_state = st * 10 + g_calls; }
typedef struct { uint32_t st_dev; } Ps4Stat;
static uint32_t g_mounts, g_dirs, g_mount_late; static int g_root = 1;       /* /savedata0..: mounted, an empty folder; mounted while the log is written; "/" can be asked */
static int ps4_stat(const char *p, Ps4Stat *st)
{
    if (!strcmp(p, "/")) { st->st_dev = 7; return g_root ? 0 : -1; }
    const int i = strncmp(p, "/savedata", 9) ? 99 : atoi(p + 9);
    if (i > 31 || !((g_mounts | g_dirs) >> i & 1u)) return -1;
    st->st_dev = g_mounts >> i & 1u ? 100u + (uint32_t)i : 7u;
    return 0;
}
static void lg_drain(void) { g_drained++; }
static int g_last_run;                                                      /* last_run.h: written while the game still runs, before the call */
static void lr_now(void) { g_last_run = g_calls ? -1 : g_last_run + 1; }
/* the game while the io thread waits: a flip every 33 ms, shown two refreshes later, until its thread is held; the GPU; a slow display */
typedef struct { int flipPendingNum, gcQueueNum; } VoFlipStatus;
static volatile uint64_t g_mr_hold_until;
static int g_inject_on, g_mbuf_state, g_valve, g_gpu_busy, g_no_flips, g_stuck_flip, g_status_rc;   /* the two last: a flip that is never shown; the status cannot be read */
static uint64_t g_flip_t, g_held_t, g_hz_ok_t, g_hz_bad_t, g_out_t, g_gpu_t; static int g_pending, g_hz_bad = -1;   /* the display reads g_hz_bad until g_hz_ok_t, and for 100 ms at g_hz_bad_t */
static uint64_t g_seen_t, g_shown; static int g_call_pend, g_call_shown, g_call_valve; static uint64_t g_call_still, g_call_held;
/* the player goes on pressing while the program is about to end: the menu's thread and the game both read it */
#define PAD_L2 0x0100u
#define PAD_R2 0x0200u
static void pad_keep(PadDataRaw *p, int n, uint64_t now);
static void pad_menu_real(const PadDataRaw *latest);
static uint32_t g_thumb, g_leaked, g_reads, g_worked;
static void thumb(void)
{
    PadDataRaw st; memset(&st, 0, sizeof(st));
    st.buttons = g_thumb; st.lx = st.ly = st.rx = st.ry = 0x80; st.timestamp = g_now;
    const int was = g_menu_open;
    g_pad_menu_t = g_now; """ + POLL + r"""
    g_worked += g_menu_open != was;
    pad_keep(&st, 1, g_now); g_reads++; g_leaked |= st.buttons;
}
static void sceKernelUsleep(unsigned us)
{
    for (unsigned left = us; g_thumb && left > 16000u; left -= 16000u) { g_now += 16000u; us -= 16000u; thumb(); }
    g_now += us;
    if (g_now < g_mr_hold_until) { if (!g_held_t) g_held_t = g_now; } else g_held_t = 0;
    while (g_now - g_flip_t >= 33000u) {
        g_flip_t += 33000u;
        if (g_flip_t + 1000000u < g_now) g_flip_t = g_now;
        if (g_pending > g_stuck_flip) g_pending--;
        if (!g_held_t && !g_no_flips) { g_flips++; if (g_pending < 2) g_pending++; if (!strcmp(g_osd_toast, "RESTARTING THE GAME") && g_menu_open != 1 && g_now < g_osd_toast_until) g_shown++; }
    }
}
static int read_flip_status(int h, VoFlipStatus *fs) { (void)h; if (g_status_rc) return g_status_rc; fs->flipPendingNum = g_pending; fs->gcQueueNum = g_pending ? 1 : 0; return 0; }
static int valve_hibernate_and_drain_gpu(void) { g_valve++; g_gpu_t = g_now + 30000u; return 1; }
static int g_mount_at_rest;                                                  /* a save begins while the flips run out */
static int canvas_release_blocked(void) { if (g_mount_at_rest && g_mr_hold_until) g_mounts = 1u; return g_gpu_busy || g_now < g_gpu_t; }
static int key(const char *k);
static int32_t sceSystemServiceLoadExec(const char *path, char *const argv[])
{
    g_calls++; g_wanted_at = g_wanted; g_hz_at = g_out_hz;
    g_call_pend = g_pending; g_call_shown = (int)g_shown; g_call_valve = g_valve; g_call_still = g_now - g_out_t; g_call_held = g_held_t ? g_now - g_held_t : 0; g_saved_at = key("render_mode") * 10 + g_drained;
    if (strcmp(path, "/app0/eboot.bin") || argv) g_calls += 1000;
    return g_answer;
}
"""
for a, b in (("static int hz_query_active(int v) { (void)v; return g_out_hz; }", "static int hz_query_active(int v);"),
             ("static void hz_revert(void) { g_out_hz = 60; g_reverts++; }", "static void hz_revert(void);")):
    assert STUBS.count(a) == 1
    STUBS = STUBS.replace(a, b)
STUBS += r"""
static int hz_query_active(int v)
{
    (void)v;
    if (g_now < g_hz_ok_t || (g_hz_bad_t && g_now - g_hz_bad_t < 100000u)) { g_out_t = g_now; return g_hz_bad; }
    return g_out_hz;
}
static void hz_revert(void) { sceKernelUsleep(2500000); g_out_hz = 60; g_reverts++; g_out_t = g_now; g_mounts |= g_mount_late; }
"""
a = "    g_out_hz = code == 13u ? 120 : code == 12u ? 100 : 60;\n"
assert STUBS.count(a) == 1 and PROGRAM.count("pad_menu_real(&p);") == 1
STUBS = STUBS.replace(a, a + '    snprintf(g_osd_toast, sizeof(g_osd_toast), "HDMI OUTPUT: %d HZ", g_out_hz);\n')
PROGRAM = PROGRAM.replace("pad_menu_real(&p);", POLL.replace("&st", "&p"))
PROGRAM = PROGRAM[:PROGRAM.index("static int part_a(void)")].replace("        menu_save_io(g_now);\n", "        menu_save_io(g_now);\n        menu_restart_io(g_now);\n") + r"""
static void hold(uint32_t b, int ms) { for (; ms > 0; ms -= 20) { pad(b); io(20); } }
static void begin(void)
{
    g_rm = OPT_RM_OPEN; g_uc = OPT_UC_OPEN; g_boot = 0; g_answer = 0; g_look = 0;
    start(PROFILE);
    g_mr_hold_until = 0; g_inject_on = 8; g_mbuf_state = 1; g_valve = g_gpu_busy = g_no_flips = g_stuck_flip = g_status_rc = g_pending = 0; g_hz_ok_t = g_hz_bad_t = 0; g_shown = 0; g_hz_bad = -1;
    g_calls = g_last_run = g_drained = g_hz_at = g_saved_at = g_told = g_wanted = g_wanted_at = 0; g_mounts = g_dirs = g_mount_late = 0; g_root = 1;
    open_menu();
}
static void waiting(void) { begin(); go(OPT_ROW_RENDER); press(PAD_RIGHT); }   /* "restart the game" is on the row */
static void twice(void) { press(PAD_CROSS); io(300); press(PAD_CROSS); }
int main(void)
{
    g_part = "1 the program";
    static const struct { const char *path; int module, yes; } prog[] = {
        { "/app0/eboot.bin", 1, 1 }, { 0, 1, 1 }, { "", 1, 1 }, { "eboot.bin", 1, 1 }, { "/mnt/sandbox/TITLE00001_000/app0/eboot.bin", 1, 1 },
        { "/app0/second.bin", 0, 0 }, { 0, 0, 0 }, { "/app0/second.bin", 1, 0 }, { "/app0/multi/eboot.bin", 1, 0 }, { "/app0/eboot.bin2", 1, 0 } };
    for (int i = 9; i >= 0; i--) {
        g_path = prog[i].path; g_module = prog[i].module; g_mr_first = -1;
        waiting(); CHECK(ASK == prog[i].yes);
        twice(); if (g_calls != prog[i].yes) printf("program %d\n", i);
        CHECK(g_calls == prog[i].yes && (prog[i].yes || (!ASK && g_menu_open && g_cfg.render_mode == 1)));
        for (int k = 0; k < 9 && !prog[i].yes; k++) twice();
        CHECK(g_calls == prog[i].yes);
    }

    g_part = "2 the question";
    waiting(); CHECK(ASK == 1 && !g_saves && !g_cfg.render_mode);                         /* picked, nothing else */
    press(PAD_CROSS); CHECK(ASK == 2 && !g_calls && g_menu_open && g_cfg.render_mode == 1);
    io(7000); CHECK(ASK == 2 && !g_calls && g_menu_open);
    press(PAD_CROSS); CHECK(g_wanted_at && g_wanted && g_calls == 1 && g_saved_at == 11 && g_hz_at == 60 && g_menu_open == 2 && !strcmp(g_osd_toast, "RESTARTING THE GAME") && g_osd_toast_until > g_now);   /* 2: the message, no menu */
    twice(); io(20000); CHECK(g_calls == 1 && !g_menu_open);

    g_part = "3 taken back";
    waiting(); press(PAD_CROSS); io(8000); CHECK(ASK == 1 && !g_calls); press(PAD_CROSS); CHECK(ASK == 2 && !g_calls); press(PAD_CIRCLE); CHECK(ASK == 1 && g_menu_open && !g_calls);
    press(PAD_CROSS); CHECK(ASK == 2 && !g_calls); io(300); press(PAD_CROSS); CHECK(g_calls == 1);                 /* asked anew each time */
    static const uint32_t back[] = { PAD_UP, PAD_DOWN, PAD_LEFT, PAD_RIGHT, PAD_TRIANGLE, PAD_SQUARE, PAD_L3, PAD_R3, 0x100, 0x200, 0x400, 0x800 };
    for (int i = 0; i < 12; i++) {
        waiting(); press(PAD_RIGHT); press(PAD_CROSS); CHECK(ASK == 2); io(300); press(back[i]); CHECK(ASK == 1 && g_menu_open);
        press(PAD_CROSS); CHECK(!g_calls);                                                  /* a first press again, or on another row */
        waiting(); press(PAD_CROSS); io(300); press(PAD_CROSS | back[i]); CHECK(!g_calls);  /* two at once are no answer */
    }
    waiting(); press(PAD_CROSS); press(PAD_CIRCLE); CHECK(g_menu_open); press(PAD_CIRCLE); io(1000); CHECK(!g_menu_open && !g_calls && key("render_mode") == 1);
    open_menu(); go(OPT_ROW_RENDER); CHECK(ASK == 1); press(PAD_CROSS); CHECK(ASK == 2 && !g_calls);
    press(PAD_OPTIONS); io(500); CHECK(!g_menu_open); open_menu(); go(OPT_ROW_RENDER); CHECK(ASK == 1); press(PAD_CROSS); CHECK(!g_calls);
    waiting(); go(OPT_ROW_UNCAP); press(PAD_RIGHT); go(OPT_ROW_RENDER); pad(PAD_CROSS); pad(PAD_CROSS | PAD_DOWN); io(50); pad(0); io(50); CHECK(ASK == 1); press(PAD_CROSS); CHECK(!g_calls);   /* gone before the io thread saw the press */

    waiting(); press(PAD_CROSS); io(300); press(PAD_SQUARE); CHECK(ASK == 1 && g_menu_edit.render_mode == 1); press(PAD_SQUARE); CHECK(!g_menu_edit.render_mode);     /* with the question on the line it only takes that back */

    g_part = "3a rows that come and go by themselves";
    waiting(); go(OPT_ROW_UNCAP); g_rm = OPT_RM_HIDDEN; g_menu_edit.render_mode = 0; press(PAD_RIGHT); CHECK(g_menu_edit.uncap_auto == 1 && g_menu_edit.upscaler == 1 && g_menu_row == OPT_ROW_UNCAP);   /* one in front of it has gone */
    press(PAD_CROSS); CHECK(ASK == 2); io(300); press(PAD_CROSS); CHECK(g_calls == 1);
    begin(); g_rm = OPT_RM_HIDDEN; go(OPT_ROW_OPACITY); g_rm = OPT_RM_OPEN; const int op = g_menu_edit.menu_opacity; press(PAD_LEFT); CHECK(g_menu_edit.menu_opacity == op - 5); g_uc = OPT_UC_HIDDEN; press(PAD_LEFT); CHECK(g_menu_edit.menu_opacity == op - 10);
    begin(); go(OPT_ROW_RENDER); g_rm = OPT_RM_HIDDEN; press(PAD_DOWN); CHECK(g_menu_row != OPT_ROW_RENDER);                                                               /* it has gone itself */

    g_part = "3b a button that bounces, a button that is held";
    waiting(); pad(PAD_CROSS); io(20); pad(0); io(20); pad(PAD_CROSS); io(100); CHECK(ASK == 2 && !g_calls); pad(0); io(20); pad(PAD_CROSS); io(20); CHECK(!g_calls); pad(0); io(300); press(PAD_CROSS); CHECK(g_calls == 1);
    waiting(); hold(PAD_CROSS, 7000); CHECK(ASK == 2 && !g_calls); hold(PAD_CROSS, 20000); CHECK(ASK == 1 && !g_calls); pad(0);

    g_part = "4 the other buttons";
    static const uint32_t other[] = { PAD_L3, PAD_R3, PAD_UP, PAD_DOWN, PAD_LEFT, PAD_RIGHT, PAD_TRIANGLE, PAD_SQUARE, PAD_OPTIONS, PAD_CIRCLE, 0x100, 0x200, 0x400, 0x800, 0x100000, 0 };
    for (int i = 0; i < 16; i++) { waiting(); press(other[i]); io(300); press(other[i]); hold(other[i], 9000); CHECK(!g_calls); pad(0); }
    waiting(); press(PAD_CROSS | 0x100000); io(300); press(PAD_CROSS | 0x100000); CHECK(g_calls == 1);                    /* a finger on the touch pad is no button */

    g_part = "5 the other rows";
    for (int row = 0; row <= OPT_ROW_UNCAP; row++) {
        begin(); go(row); g_boot = 0; twice(); twice(); CHECK(!g_calls && ASK == 1);         /* nothing changed: nothing waits */
    }
    static const struct { int rm, boot, uc, row, yes; } t[] = {
        { OPT_RM_TRY, 1, OPT_UC_OPEN, OPT_ROW_RENDER, 0 }, { OPT_RM_ON, 1, OPT_UC_OPEN, OPT_ROW_RENDER, 0 }, { OPT_RM_NEXT, 1, OPT_UC_OPEN, OPT_ROW_RENDER, 1 },
        { OPT_RM_NONE, 1, OPT_UC_OPEN, OPT_ROW_RENDER, 0 }, { OPT_RM_ON, 3, OPT_UC_OPEN, OPT_ROW_RENDER, 1 }, { OPT_RM_LIVE, 1, OPT_UC_OPEN, OPT_ROW_RENDER, 0 },
        { OPT_RM_FILE, 3, OPT_UC_OPEN, OPT_ROW_RENDER, 0 }, { OPT_RM_NEXT, 1, OPT_UC_OPEN, OPT_ROW_OPACITY, 0 }, { OPT_RM_TRY, 1, OPT_UC_ON, OPT_ROW_UNCAP, 1 },
        { OPT_RM_SOON, 3, OPT_UC_OPEN, OPT_ROW_RENDER, 0 }, { OPT_RM_PICK, 3, OPT_UC_OPEN, OPT_ROW_RENDER, 0 } };                                            /* one press, no question */
    for (int i = 0; i < 11; i++) {
        waiting(); g_rm = t[i].rm; g_boot = t[i].boot; g_uc = t[i].uc;
        go(t[i].row); if (t[i].row == OPT_ROW_UNCAP) press(PAD_RIGHT);
        twice(); if (g_calls != t[i].yes) printf("case %d\n", i); CHECK(g_calls == t[i].yes && g_cfg.render_mode == 1);
    }

    g_part = "6 not known yet, a pad without time stamps, a pad nobody reads";
    waiting(); g_look = 1; press(PAD_CROSS); io(900); CHECK(ASK == 1 && !g_calls); g_look = 0; io(20); CHECK(ASK == 2); io(300); press(PAD_CROSS); CHECK(g_calls == 1);
    waiting(); g_look = 1; press(PAD_CROSS); io(100); g_look = 0; g_rm = OPT_RM_SOON; io(100); CHECK(ASK == 1); press(PAD_CROSS); io(300); press(PAD_CROSS); CHECK(!g_calls);   /* it takes it in the game */
    waiting(); g_look = 1; press(PAD_CROSS); io(100); press(PAD_UP); g_look = 0; io(500); press(PAD_DOWN); CHECK(ASK == 1 && !g_calls);
    g_no_ts = 1; waiting(); twice(); CHECK(g_calls == 1); g_no_ts = 0;                       /* time stamps of 0 (review 4, 15) */
    waiting(); pad(PAD_CROSS); io(30000); CHECK(!g_calls && ASK == 1); pad(0); pad(PAD_CROSS); io(100); CHECK(!g_calls && ASK == 2); pad(0);

    g_part = "7 the output rate";
    put_file("hz_confirmed.ini", 0);
    waiting(); go(OPT_ROW_HZ); press(PAD_LEFT); press(PAD_CROSS); CHECK(g_out_hz == 120 && g_hz_confirm_until);
    go(OPT_ROW_RENDER); io(1600); press(PAD_CROSS); CHECK(!g_calls && ASK == 1 && !g_hz_confirm_until && g_out_hz == 120); io(300);   /* that press was the answer */
    const int rev = g_reverts; twice(); CHECK(g_calls == 1 && g_hz_at == 60 && g_reverts == rev + 1 && key("target_hz") == 120 && key("render_mode") == 1);
    io(5000); CHECK(g_out_hz == 60);                                                       /* and it stays at 60 while the game ends */
    put_file("hz_confirmed.ini", 0);
    waiting(); go(OPT_ROW_HZ); press(PAD_LEFT); for (int i = 0; i < 20 && g_menu_row != OPT_ROW_RENDER; i++) { pad(PAD_DOWN); g_now += 5000; pad(0); g_now += 5000; }
    CHECK(g_menu_row == OPT_ROW_RENDER && g_out_hz == 60); press(PAD_CROSS); CHECK(g_out_hz == 120 && g_hz_confirm_until && ASK == 1);              /* picked with it: one question at a time */
    io(1600); press(PAD_CROSS); CHECK(!g_calls && !g_hz_confirm_until && ASK == 1); twice(); CHECK(g_calls == 1);

    g_part = "8 refused";
    waiting(); go(OPT_ROW_HZ); press(PAD_LEFT); press(PAD_CROSS); go(OPT_ROW_RENDER); CHECK(g_out_hz == 120);
    g_answer = -1; twice(); CHECK(g_wanted_at && !g_wanted && g_calls == 1 && !g_menu_open && !strncmp(g_osd_toast, "RESTART REFUSED", 15) && strlen(g_osd_toast) < 39);
    io(1000); CHECK(g_out_hz == 120 && key("target_hz") == 120 && g_calls == 1);
    waiting(); g_answer = -1; twice(); CHECK(g_calls == 1 && !g_hz_apply_req); open_menu(); go(OPT_ROW_RENDER); twice(); CHECK(g_calls == 2);

    g_part = "8b frame generation is no longer tried";
    begin(); g_retry = 1; CHECK(!g_menu_sel && g_menu_edit.framegen); press(PAD_CROSS); io(300); CHECK(ASK == 2 && g_state == -1);   /* the first row */
    press(PAD_CROSS); CHECK(g_calls == 1 && g_state == 10);                                  /* one more start with the memory taken late, noted before it */
    g_state = -1; waiting(); twice(); CHECK(g_calls == 1 && g_state == -1);                  /* asked for on another row: that is not touched */
    g_retry = 0; begin(); twice(); CHECK(!g_calls && g_state == -1);

    g_part = "9 cannot be saved";
    for (int how = 1; how <= 4; how++) {
        waiting(); g_fail = how; twice();
        CHECK(!g_wanted && !g_calls && !g_menu_open && !strncmp(g_osd_toast, "NOT SAVED", 9) && key("render_mode") == -1); g_fail = 0;
    }

    g_part = "9b a save is open";
    for (int i = 0; i < 17; i += i ? 1 : 15) {
        waiting(); g_mounts = 1u << i; twice(); if (i == 16) { CHECK(g_calls == 1); continue; }
        CHECK(!g_calls && !g_told && !g_menu_open && !strcmp(g_osd_toast, "SAVING, WAIT") && g_osd_toast_until > g_now && key("render_mode") == 1); twice(); CHECK(!g_calls);
        g_mounts = 0; io(5000); CHECK(!g_calls); open_menu(); go(OPT_ROW_RENDER); twice(); CHECK(g_calls == 1 && g_told == 1 && !strcmp(g_osd_toast, "RESTARTING THE GAME"));
    }
    waiting(); g_dirs = 0xFFFFu; twice(); CHECK(g_calls == 1 && g_last_run == 1);                              /* the folders stay behind, empty */
    waiting(); g_dirs = 0xFFFFu; g_mounts = 4u; twice(); CHECK(!g_calls);
    waiting(); g_root = 0; twice(); CHECK(g_calls == 1); waiting(); g_root = 0; g_mounts = 1u; twice(); CHECK(!g_calls);
    waiting(); go(OPT_ROW_HZ); press(PAD_LEFT); press(PAD_CROSS); go(OPT_ROW_RENDER); CHECK(g_out_hz == 120);
    const int before = g_reverts; g_mounts = 1u; twice(); CHECK(!g_calls && g_reverts == before && g_out_hz == 120);     /* the display is left alone */
    g_mr_hold_until = 0; g_mounts = 0; g_mount_late = 1u; open_menu(); go(OPT_ROW_RENDER); twice(); CHECK(!g_calls && g_reverts == before + 1 && !strcmp(g_osd_toast, "SAVING, WAIT")); io(1000); CHECK(g_out_hz == 120);   /* it began while the display changed */

    g_part = "9c at rest";
#define AT120() do { waiting(); go(OPT_ROW_HZ); press(PAD_LEFT); press(PAD_CROSS); go(OPT_ROW_RENDER); CHECK(g_out_hz == 120); } while (0)
    AT120(); twice();
    CHECK(g_calls == 1 && g_hz_at == 60 && g_call_still >= 2000000u && g_call_still < 2600000u && g_call_shown >= 3 && g_call_valve == 2 && !g_call_pend && g_call_held >= 30000u);
    { uint32_t f = g_flips; sceKernelUsleep(5000000); CHECK(g_flips == f && g_out_hz == 60); }          /* the game's thread stays where it is ... */
    sceKernelUsleep(6000000); { uint32_t f = g_flips; sceKernelUsleep(1000000); CHECK(g_flips > f); }   /* ... but not for ever, should the system never end the program */
    waiting(); twice(); CHECK(g_calls == 1 && g_call_shown >= 3 && g_call_valve == 1 && !g_call_pend && g_call_held >= 30000u);   /* at 60 Hz: no two seconds */
    waiting(); g_mbuf_state = 0; twice(); CHECK(g_calls == 1 && !g_call_valve);                       /* nothing is generated in this start */
    AT120(); g_hz_bad = 120; g_hz_ok_t = g_now + 6200000u; twice(); CHECK(g_calls == 1 && g_call_still >= 2000000u && g_hz_at == 60);   /* it follows late */
    AT120(); g_hz_bad_t = g_now + 3800000u; twice(); CHECK(g_calls == 1 && g_call_still >= 2000000u);    /* it is away once more */
    for (int bad = -1; bad <= 120; bad += 121) {                                                     /* it never comes back, or nobody can tell */
        AT120(); g_hz_bad = bad; g_hz_ok_t = ~0ull; uint64_t t = g_now; twice();
        /* told at the press since review 17 (the wait counts as the player's end too) and taken back: g_wanted 0. Until then "Unlock FPS" was told only right before the call */
        CHECK(!g_calls && !g_wanted && !g_mr_hold_until && g_told == 1 && !strncmp(g_osd_toast, "RESTART REFUSED", 15) && g_now - t < 13000000u); g_hz_ok_t = 0;
        uint32_t f = g_flips; sceKernelUsleep(1000000); CHECK(g_flips > f); io(1000); CHECK(g_out_hz == 120);
    }
    static const struct { int *v; int to; } dead[] = { { &g_gpu_busy, 1 }, { &g_no_flips, 1 }, { &g_stuck_flip, 1 }, { &g_status_rc, -1 } };
    for (int i = 0; i < 4; i++) { waiting(); *dead[i].v = dead[i].to; g_pending = 1; uint64_t t = g_now; twice(); CHECK(g_calls == 1 && g_now - t < 4000000u); *dead[i].v = 0; }
    waiting(); g_answer = -1; twice(); CHECK(g_calls == 1 && !g_mr_hold_until); { uint32_t f = g_flips; sceKernelUsleep(200000); CHECK(g_flips > f); }
    waiting(); g_mount_at_rest = 1; twice(); CHECK(!g_calls && !g_mr_hold_until && !strcmp(g_osd_toast, "SAVING, WAIT")); g_mount_at_rest = 0;

    g_part = "9d until the program ends";
    static const uint32_t thumbs[] = { PAD_CROSS, PAD_CIRCLE, PAD_OPTIONS, PAD_L3 | PAD_R3, PAD_UP };
    for (int i = 0; i < 5; i++) {
        AT120(); press(PAD_CROSS); io(300); g_thumb = thumbs[i]; g_leaked = g_reads = g_worked = 0; press(PAD_CROSS);
        CHECK(g_calls == 1 && g_menu_open == 2 && g_reads > 200 && !g_leaked && !g_worked && !strcmp(g_osd_toast, "RESTARTING THE GAME") && g_osd_toast_until > g_now);   /* 4 s and more */
        for (int k = 0; k < 1030; k++) { io(10); thumb(); if (g_menu_open == 2) CHECK(!g_leaked); }
        CHECK(g_menu_open == (i == 3)); g_menu_open = 0; g_thumb = 0; thumb(); thumb(); g_thumb = PAD_SQUARE; g_leaked = 0; thumb(); CHECK(g_leaked == PAD_SQUARE); g_thumb = 0;   /* the system never ended it: the game has its pad again, and the two sticks open the menu */
    }
    AT120(); g_answer = -1; g_thumb = PAD_CROSS; g_leaked = 0; twice(); CHECK(g_calls == 1 && !g_menu_open && g_out_hz == 120 && !strncmp(g_osd_toast, "RESTART REFUSED", 15) && !g_leaked); g_thumb = 0;   /* the picture is back, and the reason is on it */
    AT120(); g_mount_late = 1u; twice(); CHECK(!g_calls && !g_menu_open && g_out_hz == 120 && !strcmp(g_osd_toast, "SAVING, WAIT") && g_osd_toast_until > g_now + 4000000ull); io(3000); CHECK(!strcmp(g_osd_toast, "SAVING, WAIT"));
    put_file("hz_confirmed.ini", 0); g_no_edid = 1; g_answer = 0; waiting(); go(OPT_ROW_HZ); press(PAD_LEFT); press(PAD_CROSS); io(1600); press(PAD_CROSS); go(OPT_ROW_RENDER); CHECK(g_out_hz == 120 && !g_hz_confirm_until);
    g_answer = -1; press(PAD_CROSS); io(300); pad(PAD_CROSS); io(60); pad(0); CHECK(g_calls == 1 && !g_menu_open && g_out_hz == 120 && g_hz_confirm_until && strncmp(g_osd_toast, "RESTART", 7)); io(1600); press(PAD_CROSS); CHECK(!g_hz_confirm_until); g_no_edid = 0;   /* a rate that is asked about again: that question stands */

    g_part = "9e a size that nobody has rested on yet goes with a restart from another row";
    begin(); g_live = 1; go(OPT_ROW_RENDER); press(PAD_RIGHT); CHECK(rm_waits(g_menu_edit.render_mode) && !g_cfg.render_mode); go(OPT_ROW_UNCAP); press(PAD_RIGHT); CHECK(!g_cfg.render_mode && key("render_mode") < 1);
    twice(); CHECK(g_calls == 1 && key("render_mode") == 1 && key("uncap_auto") == 1); g_live = 0;

    g_part = "10 the texts";
    const char *h[] = { opt_hints(0, opt_stat(OPT_READY, "please restart it")), opt_hints(1, opt_stat(OPT_READY, "")), opt_hints(1, opt_stat(OPT_READY, "please restart")), opt_hints(2, opt_stat(OPT_READY, "restart")), opt_hints(2, opt_stat(OPT_READY, 0)) };
    for (int i = 0; i < 5; i++) {
        int n = 0; for (const char *p = h[i]; *p; p++) n += (*p & 0xC0) != 0x80;
        CHECK(n <= 35 && strlen(h[i]) < 48);
        CHECK((h[i] == h[0]) == (i == 0 || i == 1 || i == 4));
    }
    CHECK(strstr(h[2], "RESTART THE GAME") && strstr(h[2], "SAVE") && strstr(h[3], "RESTART, UNSAVED LOST") && strstr(h[3], "LATER") && strlen(OPT_ASK) <= 38 && strstr(OPT_ASK, "unsaved progress is lost") && !strstr(h[2], "HOLD") && !strstr(h[3], "HOLD"));
    CHECK(!opt_wants_restart(opt_stat(OPT_READY, "restar")) && !opt_wants_restart(opt_stat(OPT_READY, "")) && opt_wants_restart(opt_stat(OPT_LIMITED, "1 mid buf: save, restart")));
    /* a new start is asked for exactly where one changes something, and every other text of the two rows says something else */
    for (int st = OPT_RM_HIDDEN; st <= OPT_RM_PICK; st++) for (int m = 0; m < 5; m++) for (int b = 0; b < 5; b++) {   /* to the end of the list: it stopped at NOHALF before */
        OptState o; memset(&o, 0, sizeof(o)); o.render_mode = m; o.rm = st; o.rm_boot = b;
        const int live = st == OPT_RM_HIDDEN || st == OPT_RM_FILE || st == OPT_RM_LIVE || st == OPT_RM_WAIT || st == OPT_RM_SOON || st == OPT_RM_LOOK || st == OPT_RM_PICK || (m && (st == OPT_RM_NONE || st == OPT_RM_CRASHED));
        const int want = !live && (m != b || (m && (st == OPT_RM_NEXT || st == OPT_RM_OPEN || st == OPT_RM_STEP)));
        if (opt_wants_restart(opt_render(&o)) != want) { printf("render %d %d %d: %s\n", st, m, b, opt_render(&o).why); return 1; }
        CHECK(!m || st == OPT_RM_HIDDEN || opt_render(&o).why[0]);
        CHECK((opt_render(&o).st == OPT_ACTIVE) == !!strstr(opt_render(&o).why, "it works"));
    }
    for (int nx = 1; nx <= 3; nx++) for (int d60 = 0; d60 < 2; d60++) for (int hz = 60; hz <= 120; hz += 60) for (int out = 60; out <= 120; out += 60) for (int row = 0; row <= OPT_ROW_LOCK + 1; row++) {
        OptState o; memset(&o, 0, sizeof(o)); o.framegen = 1; o.fg_next = nx; o.detected_60fps = d60; o.target_hz = hz; o.out_hz = out; o.fps_lock = 60; o.game_vectors = o.hud_protect = o.force_fg = 1; o.fg_mult = 3;
        const int own = opt_wants_restart(opt_row_stat(&o, OPT_ROW_FG));
        CHECK(own == (nx == 1 && !(d60 && hz == 60 && out == 60)) && (!opt_wants_restart(opt_row_stat(&o, row)) || own)); if (row == OPT_ROW_MULT) CHECK(opt_wants_restart(opt_row_stat(&o, row)) == own);
    }
    for (int st = OPT_UC_HIDDEN; st <= OPT_UC_FILE; st++) for (int m = 0; m < 2; m++) for (int b = 0; b < 2; b++) {
        OptState o; memset(&o, 0, sizeof(o)); o.uncap_auto = m; o.uc = st; o.uc_boot = b;
        const int live = st == OPT_UC_HIDDEN || st == OPT_UC_FILE || (m && (st == OPT_UC_NONE || st == OPT_UC_FREE));
        const int want = !live && (m != b || (m && (st == OPT_UC_NEXT || st == OPT_UC_OPEN)));
        if (opt_wants_restart(opt_uncap(&o)) != want) { printf("uncap %d %d %d: %s\n", st, m, b, opt_uncap(&o).why); return 1; }
        CHECK(!m || st == OPT_UC_HIDDEN || opt_uncap(&o).why[0]);
        CHECK((opt_uncap(&o).st == OPT_ACTIVE) == !!strstr(opt_uncap(&o).why, "it works"));
    }
    return 0;
}
"""
FNS = FNS + ("@RESTART@", "@KEEP@")
_fn = extract_function
WHOLE = {"@RESTART@": RESTART.replace("#pragma once\n", ""), "@KEEP@": CORE}
extract_function = lambda src, sig: WHOLE[sig] if sig in WHOLE else _fn(src, sig)   # noqa: E731

M = [
    ("in every program", "g_menu_open && mr_first_program();", "g_menu_open;"),
    ("whatever the path says", '(!in || !strcmp(in, "/app0/eboot.bin"))', "1"),
    ("only where the path is told", '(!in || !strcmp(in, "/app0/eboot.bin"))', 'in && !strcmp(in, "/app0/eboot.bin")'),
    ("whatever the modules say", "rs_image(&mi) && ", ""),
    ("without a question", "press == 1 && waits > 0 ? now + MR_ASK_US : 0", "0"),
    ("at the first press", "if (press != 2 || waits <= 0) return;", "if (waits <= 0) return;"),
    ("any row", "return !opt_wants_restart(opt_row_stat(&s, vis[sel])) ? 0 : vis[sel] == OPT_ROW_FG && s.fg_retry ? 2 : 1;", "return 1;"),
    ("one more try from any row", "vis[sel] == OPT_ROW_FG && s.fg_retry", "s.fg_retry"),
    ("no more try", "    if (waits == 2) safe_state_write(1);", "    ;"),
    ("asks before it is known", "    if (vis[sel] == OPT_ROW_RENDER && s.rm == OPT_RM_LOOK) return -1;\n", ""),
    ("forgets the press meanwhile", "    if (waits < 0) g_mr_press = press;\n", ""),
    ("two questions at once", "if (!g_mr_can || __atomic_load_n(&g_hz_confirm_until, __ATOMIC_ACQUIRE)) {", "if (!g_mr_can) {"),
    ("not saved", "    __atomic_store_n(&g_cfg_save_req, 1, __ATOMIC_RELEASE);\n    if (menu_save_io(now)) {", "    if (0) {"),
    ("a failed save", "if (menu_save_io(now)) {", "if (menu_save_io(now), 0) {"),
    ("the display stays", "        hz_revert();\n", ""),
    ("no look at the display", "if (out != 60) since = t;", ""),
    ("no two seconds", "#define MR_STILL_US 2000000ull", "#define MR_STILL_US 200000ull"),
    ("no end of the look", "t - since < MR_STILL_US && t < end", "t - since < MR_STILL_US && (t < end || g_now < end + 100000000ull)"),
    ("a display that is lost", "if (t - since < MR_STILL_US) {", "if (0) {"),
    ("the message is not seen", "    while (g_flips + g_vo_submit_flips - f0 < 3u && sceKernelGetProcessTime() - t0 < MR_SEEN_US) sceKernelUsleep(5000);\n", ""),
    ("it goes on generating", "    if (g_inject_on == 8 && g_mbuf_state == 1) (void)valve_hibernate_and_drain_gpu();   // comes back by itself (try_recover_hibernated_work_at)\n", ""),
    ("it comes back", "        if (g_inject_on == 8 && g_mbuf_state == 1) (void)valve_hibernate_and_drain_gpu();   // it may have come back meanwhile\n", ""),
    ("a GPU that never ends", " && sceKernelGetProcessTime() - t1 < MR_GPU_US", " && sceKernelGetProcessTime() - t1 < 50 * MR_GPU_US"),
    ("the game's thread runs on", "t3 + MR_WAIT_US, __ATOMIC_RELEASE", "0, __ATOMIC_RELEASE"),
    ("a flip on the way", "sceKernelGetProcessTime() - t3 < MR_IDLE_US", "0"),
    ("a flip that never comes", "sceKernelGetProcessTime() - t3 < MR_IDLE_US", "sceKernelGetProcessTime() - t3 < 50 * MR_IDLE_US"),
    ("a refused restart stands still", "    __atomic_store_n(&g_mr_hold_until, 0ull, __ATOMIC_RELEASE);\n", ""),
    ("the thread runs into the end", "    if (r >= 0) return;", "    if (r >= 0) { g_mr_hold_until = 0; return; }"),
    ("the log is lost", "    lg_drain();\n", ""),
    ("in the middle of a save", '    if (mr_saving()) { mr_say("SAVING, WAIT"); return; }\n', ""),
    ("a save that begins", "const int saving = rest && mr_saving();", "const int saving = 0;"),
    ("the first folder only", "for (int i = 0; i < 16; i++) {", "for (int i = 0; i < 1; i++) {"),
    ("an empty folder", " || (known && st.st_dev == root.st_dev)) continue;", ") continue;"),
    ("no root, no save", "(known && st.st_dev == root.st_dev)", "(!known || st.st_dev == root.st_dev)"),
    ("nothing is said, the menu stays", '    snprintf(g_osd_toast, sizeof(g_osd_toast), "RESTARTING THE GAME");   // not mr_say: the menu does not close in between\n', ""),
    ("a refusal is not said", '    else mr_say(saving ? "SAVING, WAIT" : "RESTART REFUSED: CLOSE + START GAME");\n', "    else g_menu_open = 0;\n"),
    ("120 Hz in the game that ends", "r < 0 && hz > 60 ? HZ_ASKED : 0", "hz > 60 ? HZ_ASKED : 0"),
    ("what the start did is not written", "    lr_now();   // last_run.h\n", ""),
    ("a start that died", "    start_wanted(1);", "    ;"),   # with it all of start_wanted.h, "Unlock FPS" too, which had a call of its own
    ("a refusal", "    start_wanted(0);\n", ""),
    ("the menu can be opened meanwhile", "    __atomic_store_n(&g_menu_open, 2, __ATOMIC_RELEASE);\n", ""),
    ("the pad is gone for good", "if (now >= __atomic_load_n(&g_mr_hold_until, __ATOMIC_ACQUIRE)) g_menu_open = 0;", ";"),
    ("the pad is back before the end", "if (now >= __atomic_load_n(&g_mr_hold_until, __ATOMIC_ACQUIRE)) g_menu_open = 0;", "g_menu_open = 0;"),
    ("the reason under the change of the rate", "    if (hz > 60) hz_io_tick(sceKernelGetProcessTime());", "    ;"),
    ("the reason over the question", "if (__atomic_load_n(&g_hz_confirm_until, __ATOMIC_ACQUIRE)) g_menu_open = 0;", "if (0) ;"),
    ("60 Hz after a refusal", "r < 0 && hz > 60 ? HZ_ASKED : 0", "0"),
]
P = [   # main.c pad_menu_real, menu_save_io, cfg_apply_live
    ("circle closes the menu", "        if (asked && (edge & (PAD_CIRCLE | PAD_SQUARE))) return;   // square would throw every setting away, and is not on the line then\n", ""),
    ("no button takes it back", "        __atomic_store_n(&g_mr_until, 0, __ATOMIC_RELEASE);\n        if (asked", "        if (asked"),
    ("two buttons are an answer", "} else if (asked && !other) {", "} else if (asked) {"),
    ("a press on the way to another row", "    if (other) {\n        g_mr_press = 0;\n", "    if (other) {\n"),
    ("a bounce is an answer", "if (ask - now <= MR_ASK_US - MR_READ_US) __atomic", "__atomic"),
    ("the buttons work while the program ends", "if (g_menu_open != 2) pad_menu_real(&st);", "pad_menu_real(&st);"),
    ("Left / Right give the size to the game", " slim.render_mode = g_cfg.render_mode; }", " }"),
]
fail = False
rc, out = run("restart", MAIN)
if rc:
    print(out)
    fail = True
elif len(sys.argv) == 1:
    keep = WHOLE["@RESTART@"]
    for name, a, b in M:
        assert keep.count(a) == 1, (name, keep.count(a))
        WHOLE["@RESTART@"] = keep.replace(a, b)
        rc, out = run("m_" + re.sub(r"\W", "_", name), MAIN)
        if rc != 1:
            print(f"FAIL: the broken copy \"{name}\" gives {rc}\n{out[-600:]}")
            fail = True
    WHOLE["@RESTART@"] = keep
    for name, a, b in P:
        assert MAIN.count(a) == 1, (name, MAIN.count(a))
        whole = STUBS, PROGRAM
        if POLL in a:
            STUBS, PROGRAM = STUBS.replace(POLL, b), PROGRAM.replace(POLL.replace("&st", "&p"), b.replace("&st", "&p"))
        rc, out = run("p_" + re.sub(r"\W", "_", name), MAIN.replace(a, b))
        STUBS, PROGRAM = whole
        if rc != 1:
            print(f"FAIL: the broken copy \"{name}\" gives {rc}\n{out[-600:]}")
            fail = True
    print(f"{len(M) + len(P)} broken copies")

code = {p.name: re.sub(r"//.*", "", p.read_text(encoding="utf-8", errors="replace")) for p in SRC.glob("*.[ch]")}
calls = {n: len(re.findall(r"(?<!int32_t )sceSystemServiceLoadExec\(", s)) for n, s in code.items()}
thread = _fn(MAIN, "static void *io_thread(void *arg)")
osd = _fn(MAIN, "static void osd_build_slot(")
dev = re.sub(r"#if VCFG_DEV_REMOTE\n.*?\n#(?:endif|else)", "", MAIN, flags=re.S)
for ok, what in (
    ({n: c for n, c in calls.items() if c} == {"main.c": 1, "menu_restart.h": 1}, f"who starts programs: {calls}"),
    ('sceSystemServiceLoadExec("exit", NULL);' in MAIN and 'sceSystemServiceLoadExec("exit"' not in dev, "the other one is the dev remote's quit"),
    (sum(s.count("mr_go(") for s in code.values()) == 2 and sum(s.count("menu_restart_io(") for s in code.values()) == 3, "one way in"),
    (0 < thread.index("menu_save_io(") < thread.index("menu_restart_io("), "io_thread: behind the save"),
    ("if (os.ask == 2 && opt_wants_restart(cur)) vov_cpy(m.status, OPT_ASK" in osd and "opt_hints(os.ask, cur), sizeof(m.hints));" in osd, "the menu says it"),
    ("s->ask = !g_mr_can ? 0 : __atomic_load_n(&g_mr_until, __ATOMIC_ACQUIRE) > sceKernelGetProcessTime() ? 2 : 1;" in MAIN, "the menu's state"),
    (not re.search(r"CUSA\d", RESTART), "no title in the code"),
    (re.match(r"static void lock_hold\([^)]*\)\s*\{\s*mr_flip_wait\(\);", _fn(MAIN, "static void lock_hold(")) is not None, "the game's thread waits at the end of every flip hook, before the lock"),
    (not re.search(r"mr_say\(|g_menu_open = 0", RESTART[RESTART.index('lg("MENU RESTART: the player asked'):RESTART.index("&g_menu_open, 2,")]), "from the menu to the message without a moment in which it is closed"),
    ("toast = g_menu_open != 1 && told;" in osd, "the message in place of the menu"),
    ("sceKernelGetProcessTime() < until" in _fn(MAIN, "static void mr_flip_wait(void)"), "and not for ever"),
):
    if not ok:
        print("FAIL:", what)
        fail = True
print("test_menu_restart:", "FAIL" if fail else "PASS")
sys.exit(1 if fail else 0)
