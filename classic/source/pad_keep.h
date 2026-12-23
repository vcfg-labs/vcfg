// pad_keep.h - what the game gets of the pad while the menu is open (part of main.c).
//
// The menu reads the pad by itself (main.c pad_poll_thread). The game reads it too, and what is pressed in the menu was not meant for
// it: seen on a console on 2026-12-23, cross in the menu started the story in the game's own menu behind it. So the two read functions
// of libScePad pass through here, in every build; until then only in the test builds, for the recorded routes.
//
// Why only there. A pad hook older than this repository ended games at frame 27 to 30, and patching the import tables instead ended
// others. The cause was found on 2026-11-18: on the firmware seen both functions are 16 bytes, "set a flag, jump to the common body", and
// that hook ran a copy of the jump from another address. Here the body is called directly in that case, any other function is taken only
// when its first instructions mean the same at every address, and everything else is left alone: the menu says so then.
//
// On the game's thread there is nothing but pad_keep: the work of the menu stays on the menu's own thread. While the menu is on the
// screen the game reads a pad that nobody touches. Buttons that are down when it closes stay hidden until they are let go, one by one;
// every other one is the game's at once. The same for cross and circle that answer the question about a new output rate behind a closed
// menu. Nothing is hidden without a menu on the screen (pad_menu_real closes a menu that no frame carries), nor when the menu's own
// thread has not read the pad for PAD_ALIVE_US.
//
// A start that ends before the game has read its pad through the hook for PAD_HOLDS_US counts against it, and the note is on the disk
// first: after PAD_TRIES of them in a row the hook is left out of this game, until a new version of the plugin or RETRY in the app.
// LOG_DIR/pad_hook with "0" or "off" in it leaves the hook out of every game.
#define PAD_ALIVE_US 1000000ull
#define PAD_HOLDS_US 5000000ull
#define PAD_TRIES 2

/* pad keep core (pure: tools/tests/test_menu_pad.py) */
typedef struct { volatile int32_t used, handle; uint32_t shows, down, held; int menu; } PadKeep;
static PadKeep g_pad_keep[8];
static PadKeep *pad_keep_of(int32_t handle)
{
    for (int i = 0; i < 8; i++) if (__atomic_load_n(&g_pad_keep[i].used, __ATOMIC_ACQUIRE) == 2 && g_pad_keep[i].handle == handle) return &g_pad_keep[i];
    for (int i = 0; i < 8; i++) {
        int32_t none = 0;
        if (!__atomic_compare_exchange_n(&g_pad_keep[i].used, &none, 1, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) continue;
        g_pad_keep[i].handle = handle;
        g_pad_keep[i].shows = g_menu_shows;
        __atomic_store_n(&g_pad_keep[i].used, 2, __ATOMIC_RELEASE);
        return &g_pad_keep[i];
    }
    return NULL;
}
static void pad_neutral(PadDataRaw *p, int n)   // connected, and nobody touches it; the system's own mark for "not for the game" stays
{
    for (int i = 0; i < n; i++) {
        p[i].buttons &= 0x80000000u;
        p[i].lx = p[i].ly = p[i].rx = p[i].ry = 0x80;
        p[i].l2 = p[i].r2 = 0;
    }
}
static void pad_keep(int32_t handle, PadDataRaw *p, int n, uint64_t now)
{
    PadKeep *k = pad_keep_of(handle);
    const int menu = g_menu_open && g_menu_seen && (int64_t)(now - __atomic_load_n(&g_pad_menu_t, __ATOMIC_ACQUIRE)) < (int64_t)PAD_ALIVE_US;   // it may be newer than now
    const uint32_t shows = __atomic_load_n(&g_menu_shows, __ATOMIC_ACQUIRE);
    if (!k) { if (menu) pad_neutral(p, n); return; }   // a ninth pad
    if (menu || k->menu || k->shows != shows) {   // it is there, or it was since the last read: what is down now was meant for the menu
        k->menu = menu;
        k->shows = shows;
        k->down = p[n - 1].buttons & 0x7FFFFFFFu;
        k->held = k->down;
        pad_neutral(p, n);
        return;
    }
    const uint32_t ask = __atomic_load_n(&g_hz_confirm_until, __ATOMIC_ACQUIRE) > now || g_pad_answer_until > now ? PAD_CROSS | PAD_CIRCLE : 0u;
    for (int i = 0; i < n; i++) {
        const uint32_t b = p[i].buttons & 0x7FFFFFFFu;
        k->held = (k->held | (b & ~k->down & ask)) & b;
        k->down = b;
        p[i].buttons &= ~k->held;
        if (k->held & PAD_L2) p[i].l2 = 0;
        if (k->held & PAD_R2) p[i].r2 = 0;
    }
}
/* end pad keep core */

/* padhook core */
// The whole instructions covering the first `need` bytes of a function: 0 when each of them does the same thing at
// any address (decoded, no RIP-relative operand, no relative or indirect jump or call, no return, trap or syscall),
// with *len = the bytes covered; else the reason (1 not decoded, 2 relative jump/call, 3 RIP-relative operand,
// 4 return/trap/syscall, 5 indirect jump/call) and *at = the offset of that instruction.
static int padhook_prologue_bad(const uint8_t *p, size_t need, size_t *len, size_t *at)
{
    size_t off = 0;
    *len = 0;
    while (off < need) {
        hde64s hs;
        memset(&hs, 0, sizeof(hs));
        unsigned n = hde64_disasm(p + off, &hs);
        uint8_t op = hs.opcode, op2 = hs.opcode2;
        *at = off;
        if (!n || (hs.flags & F_ERROR)) return 1;
        if ((hs.flags & F_RELATIVE) || op == 0xE8 || op == 0xE9 || op == 0xEB || (op >= 0x70 && op <= 0x7F) ||
            (op >= 0xE0 && op <= 0xE3) || (op == 0x0F && op2 >= 0x80 && op2 <= 0x8F)) return 2;
        if ((hs.flags & F_MODRM) && hs.modrm_mod == 0 && hs.modrm_rm == 5) return 3;
        if (op == 0xC3 || op == 0xC2 || op == 0xCB || op == 0xCA || (op >= 0xCC && op <= 0xCF) || op == 0xF4 ||
            (op == 0x0F && (op2 == 0x05 || op2 == 0x07 || op2 == 0x0B || op2 == 0x34 || op2 == 0x35))) return 4;
        if (op == 0xFF && hs.modrm_reg >= 2 && hs.modrm_reg <= 5) return 5;
        off += n;
    }
    *len = off;
    return 0;
}
// On the owner's firmware (seen on the console 2026-11-18, first bytes logged by the refusal) the two read functions
// are 16-byte thunks: 'xor edx,edx ; jmp impl' (ReadState: 31 d2 e9 rel32) and 'xor ecx,ecx ; jmp impl' (Read:
// 31 c9 e9 rel32), then nine nops; the Ext twins load 1 instead of 0 and jump to the same implementation. That is
// why an unrelocated copy of these bytes crashed. Such a thunk needs no trampoline at all: the hook calls the
// implementation itself with the flag the thunk would have set. 1 when p is exactly that thunk, with *disp = the
// distance from p to the implementation.
static int padhook_thunk(const uint8_t *p, uint8_t xor_modrm, int64_t *disp)
{
    if (p[0] != 0x31u || p[1] != xor_modrm || p[2] != 0xE9u) return 0;
    for (int i = 7; i < 16; i++) if (p[i] != 0x90u) return 0;
    int32_t rel = (int32_t)((uint32_t)p[3] | ((uint32_t)p[4] << 8) | ((uint32_t)p[5] << 16) | ((uint32_t)p[6] << 24));
    *disp = 7 + (int64_t)rel;
    return *disp != 0;
}
/* end padhook core */
static int g_padhook_s, g_padhook_r;            // which functions are hooked: they get their bytes back when the plugin is unloaded
typedef int32_t (*PadImplState)(int32_t, void *, int32_t);            // the thunk's target: (handle, data, ext flag)
typedef int32_t (*PadImplRead)(int32_t, void *, int32_t, int32_t);    // (handle, data, count, ext flag)
static uintptr_t g_padimpl_s, g_padimpl_r;      // set when the function was a thunk: called directly, no trampoline
static uint8_t g_padsave_s[16], g_padsave_r[16];   // the thunk's bytes, put back at unload
static volatile uint64_t g_pad_game_first;      // the first read of the game that came through a hook

// A read of the game. Test builds: the real pad is recorded before anything is taken out of it, and a replayed route replaces it after:
// the menu always works from the real pad, never from a route.
static void pad_game_read(int32_t handle, PadDataRaw *pkts, int count)
{
    const uint64_t now = sceKernelGetProcessTime();
    if (!g_pad_game_first) g_pad_game_first = now;
    __atomic_store_n(&g_pad_game_t, now, __ATOMIC_RELEASE);
    REM_REC(handle, pkts, count);
    pad_keep(handle, pkts, count, now);
    REM_PLAY(handle, pkts, count);
    REM_AUTO(pkts, count);
}
// One read is processed once: the thread marks itself before the library runs, so a read made inside it (the library calling its other
// entry) goes straight through, and so do the reads of the menu's own thread.
static int padhook_enter(void)
{
    int tid = scePthreadGetthreadid();
    if (tid == __atomic_load_n(&g_pad_menu_tid, __ATOMIC_ACQUIRE)) return -1;
    return tid_guard_enter(g_in_pad_tid, tid);
}
static int32_t padhook_read_state(int32_t handle, void *data)
{
    int slot = padhook_enter();
    int32_t r = g_padimpl_s ? ((PadImplState)g_padimpl_s)(handle, data, 0)
                            : HOOK_CONTINUE(scePadReadState, int32_t (*)(int32_t, void *), handle, data);
    if (slot >= 0) {
        if (r == 0 && data) {
            g_pad_calls[0]++;
            pad_game_read(handle, (PadDataRaw *)data, 1);
        }
        tid_guard_leave(g_in_pad_tid, slot);
    }
    return r;
}
static int32_t padhook_read(int32_t handle, void *data, int32_t num)
{
    int slot = padhook_enter();
    int32_t r = g_padimpl_r ? ((PadImplRead)g_padimpl_r)(handle, data, num, 0)
                            : HOOK_CONTINUE(scePadRead, int32_t (*)(int32_t, void *, int32_t), handle, data, num);
    if (slot >= 0) {
        if (r > 0 && data) {
            g_pad_calls[1]++;
            pad_game_read(handle, (PadDataRaw *)data, r > 64 ? 64 : r);
        }
        tid_guard_leave(g_in_pad_tid, slot);
    }
    return r;
}
static void padhook_hex(uintptr_t fn, char *s, size_t n)   // the first 16 bytes of a function, for the log
{
    if (!fn) { snprintf(s, n, "(none)"); return; }
    const uint8_t *b = (const uint8_t *)fn;
    size_t o = 0;
    for (int i = 0; i < 16 && o + 3 <= n; i++) o += (size_t)snprintf(s + o, n - o, "%02x", b[i]);
}
// 1 hooked, 0 refused (why says the reason, or the size of the copied prologue)
static int padhook_try(Detour *d, uintptr_t fn, void *hk, const char *name, char *why, size_t whyn,
                       uint8_t xor_modrm, uintptr_t *impl, uint8_t *save)
{
    int64_t disp = 0;
    if (fn && padhook_thunk((const uint8_t *)fn, xor_modrm, &disp)) {
        // the whole 16-byte thunk becomes a jump to the hook; the hook calls the implementation itself
        if (sceKernelMprotect((void *)fn, 16, VM_PROT_ALL) != 0) { snprintf(why, whyn, "the thunk cannot be made writable"); return 0; }
        memcpy(save, (const void *)fn, 16);
        *impl = (uintptr_t)((int64_t)fn + disp);
        vcfg_write_pi14_jump((void *)fn, (uint64_t)(uintptr_t)hk, 16);
        snprintf(why, whyn, "thunk, implementation at %+lld, no trampoline", (long long)disp);
        return 1;
    }
    static const char *reason[6] = { "", "an instruction not decoded", "a relative jump or call", "a RIP-relative operand",
                                     "a return, trap or syscall", "an indirect jump or call" };
    size_t len = 0, at = 0;
    if (!fn) { snprintf(why, whyn, "not resolved"); return 0; }
    int bad = padhook_prologue_bad((const uint8_t *)fn, 14, &len, &at);
    if (bad) { snprintf(why, whyn, "%s at +%u", reason[bad], (unsigned)at); return 0; }
    if (!vcfg_hook_install(d, (uint64_t)fn, hk, name)) { snprintf(why, whyn, "install failed"); return 0; }
    snprintf(why, whyn, "%u bytes copied, %s", (unsigned)len, *(const uint8_t *)fn == 0x48u ? "pi14" : "x32");
    return 1;
}
/* pad note core (tools/tests/test_menu_pad.py) */
static int g_pad_tries = -1;   // starts in a row that ended too early with the hook in it, this one included; -1 = it has held in this game
static int pad_note(int tries)   // "none 1" is what the app looks for (menu_row_gave_up). 0 = not written
{
    char p[64], t[64];
    snprintf(p, sizeof(p), LOG_DIR "/pad-%s.txt", g_title_id);
    const int n = snprintf(t, sizeof(t), "pad hook: tries %d none %d \n", tries, tries > PAD_TRIES);
    sceKernelMkdir(LOG_DIR, 0777);
    const int fd = sceKernelOpen(p, 0x601 /*O_WRONLY|O_CREAT|O_TRUNC*/, 0666);
    if (fd < 0) return 0;
    const long w = (long)sceKernelWrite(fd, t, (size_t)n);
    sceKernelClose(fd);
    return w == n;
}
static int padhook_may(void)
{
    char p[64], t[64];
    if (mem_read_text(LOG_DIR "/pad_hook", t, sizeof(t)) && (t[0] == '0' || !strncmp(t, "off", 3))) {
        STAGE("PADHOOK: left out, " LOG_DIR "/pad_hook says so");
        return 0;
    }
    snprintf(p, sizeof(p), LOG_DIR "/pad-%s.txt", g_title_id);
    const char *at = mem_read_text(p, t, sizeof(t)) ? strstr(t, "tries ") : NULL;
    int tries = at ? at[6] == '-' ? -1 : at[6] >= '0' && at[6] <= '9' ? at[6] - '0' : 0 : 0;
    if (tries < 0) return 1;
    if (tries < PAD_TRIES && pad_note(tries + 1)) { g_pad_tries = tries + 1; return 1; }
    if (tries == PAD_TRIES) pad_note(tries + 1);
    STAGE("PADHOOK: left out of this game, %s", tries < PAD_TRIES ? "its note cannot be written" : "the last starts with it ended too early");
    return 0;
}
static void padhook_holds(void)   // the menu's thread
{
    const uint64_t last = __atomic_load_n(&g_pad_game_t, __ATOMIC_ACQUIRE);
    if (g_pad_tries < 0 || !last || last - g_pad_game_first < PAD_HOLDS_US) return;
    g_pad_tries = -1;
    pad_note(-1);
}
/* end pad note core */
// plugin_load, right after the other hooks: the game has not started reading the pad yet, so no thread runs the first bytes of these
// functions while they are rewritten. No lg() here: its file needs the C library, which is not ready yet (boot_stage.h)
static void padhook_install(void)
{
    if (!padhook_may()) return;
    uintptr_t fs = (uintptr_t)scePadReadState, fr = (uintptr_t)scePadRead;
    char hs[36], hr[36], ws[64], wr[64];
    padhook_hex(fs, hs, sizeof(hs)); padhook_hex(fr, hr, sizeof(hr));
    int ok_s = padhook_try(&Detour_scePadReadState, fs, (void *)&padhook_read_state, "scePadReadState", ws, sizeof(ws),
                           0xD2u, &g_padimpl_s, g_padsave_s);
    int ok_r = padhook_try(&Detour_scePadRead, fr, (void *)&padhook_read, "scePadRead", wr, sizeof(wr),
                           0xC9u, &g_padimpl_r, g_padsave_r);
    g_padhook_s = ok_s; g_padhook_r = ok_r;
    if (ok_s || ok_r)
        STAGE("PADHOOK: hooked%s%s%s%s%s%s: presses in the menu are not the game's (\"0\" in pad_hook: off); "
           "first bytes were ReadState %s Read %s",
           ok_s ? " scePadReadState (" : "", ok_s ? ws : "", ok_s ? ")" : "", ok_r ? " scePadRead (" : "", ok_r ? wr : "", ok_r ? ")" : "",
           hs, hr);
    if (!ok_s || !ok_r)
        STAGE("PADHOOK: REFUSED%s%s%s%s%s%s; first bytes: ReadState %s Read %s",
           ok_s ? "" : " scePadReadState (", ok_s ? "" : ws, ok_s ? "" : ")", ok_r ? "" : " scePadRead (", ok_r ? "" : wr,
           ok_r ? "" : ")", hs, hr);   // in the start's own file too: how the library begins on a firmware not seen yet
}
static void padhook_remove(void)   // plugin_unload: the pad library must not keep a jump into a plugin that is going away
{
    if (g_padhook_s) { if (g_padimpl_s) memcpy((void *)(uintptr_t)scePadReadState, g_padsave_s, 16); else UNHOOK(scePadReadState); g_padhook_s = 0; }
    if (g_padhook_r) { if (g_padimpl_r) memcpy((void *)(uintptr_t)scePadRead, g_padsave_r, 16); else UNHOOK(scePadRead); g_padhook_r = 0; }
}
