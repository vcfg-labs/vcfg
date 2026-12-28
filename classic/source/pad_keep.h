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
// menu. Nothing is hidden without a menu on the screen (pad_menu_real closes a menu that no frame carries, or whose pad is gone), nor when
// the menu's own thread has not read the pad for PAD_ALIVE_US, nor of any pad but the one the menu is worked with.
//
// A start that ends before the game has read its pad through the hook for PAD_HOLDS_US counts against it, and the note is on the disk
// first: after PAD_TRIES of them in a row the hook is left out of this game, until a new version of the plugin or RETRY in the app.
// LOG_DIR/pad_hook with "0" or "off" in it leaves the hook out of every game.
#define PAD_ALIVE_US 1000000ull
#define PAD_HOLDS_US 5000000ull
#define PAD_TRIES 2
#define PAD_UNREAD_US 60000000ull

/* pad keep core (pure: tools/tests/test_menu_pad.py) */
// Only for the pad the menu is worked with (pad_game_read): another player keeps his. All that is remembered of it is one word that changes in one piece, for
// a game may read its pad on two threads: bits 0 to 23 the buttons that are hidden until they are let go, 24 to 47 what was down at the last read,
// 48 to 61 g_menu_shows then, 62 the menu was there, 63 there has been a read. Nobody waits here: a thread of the game that waited for
// another one might stand still for good. A word that will not change in four tries: the buttons go to the game.
#define PK_BTN 0xFFFFFFull
#define PK_SHOWS (0x3FFFull << 48)
#define PK_MENU (1ull << 62)
#define PK_READ (1ull << 63)
static volatile uint64_t g_pad_word;
static void pad_neutral(PadDataRaw *p, int n)   // connected, and nobody touches it; the system's own mark for "not for the game" stays
{
    for (int i = 0; i < n; i++) {
        p[i].buttons &= 0x80000000u;
        p[i].lx = p[i].ly = p[i].rx = p[i].ry = 0x80;
        p[i].l2 = p[i].r2 = 0;
    }
}
static uint64_t pad_hide(uint64_t was, PadDataRaw *p, int n, uint32_t ask, int put)   // the word after these states; put: they are changed too
{
    uint32_t held = (uint32_t)(was & PK_BTN), down = (uint32_t)(was >> 24 & PK_BTN);
    for (int i = 0; i < n; i++) {
        const uint32_t b = p[i].buttons & (uint32_t)PK_BTN;
        held = (held | (b & ~down & ask)) & b;
        down = b;
        if (!put) continue;
        p[i].buttons &= ~held;
        if (held & PAD_L2) p[i].l2 = 0;
        if (held & PAD_R2) p[i].r2 = 0;
    }
    return (uint64_t)down << 24 | held;
}
static void pad_keep(PadDataRaw *p, int n, uint64_t now)
{
    const int menu = g_menu_open && g_menu_seen && (int64_t)(now - __atomic_load_n(&g_pad_menu_t, __ATOMIC_ACQUIRE)) < (int64_t)PAD_ALIVE_US;   // it may be newer than now
    const uint64_t shows = (uint64_t)__atomic_load_n(&g_menu_shows, __ATOMIC_ACQUIRE) << 48 & PK_SHOWS;
    const uint32_t ask = __atomic_load_n(&g_hz_confirm_until, __ATOMIC_ACQUIRE) > now || g_pad_answer_until > now ? PAD_CROSS | PAD_CIRCLE : 0u;
    for (int tries = 0; tries < 4; tries++) {
        uint64_t was = __atomic_load_n(&g_pad_word, __ATOMIC_ACQUIRE);
        const int turn = menu || (was & PK_MENU) || ((was & PK_READ) && ((was ^ shows) & PK_SHOWS));   // it is there, or it was since the last read: what is down now was meant for the menu
        const uint64_t b = p[n - 1].buttons & PK_BTN, is = PK_READ | (menu ? PK_MENU : 0u) | shows | (turn ? b << 24 | b : pad_hide(was, p, n, ask, 0));
        if (!__atomic_compare_exchange_n(&g_pad_word, &was, is, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) continue;
        if (turn) pad_neutral(p, n); else (void)pad_hide(was, p, n, ask, 1);
        return;
    }
    if (menu) pad_neutral(p, n);
}
/* end pad keep core */

/* pad share core */
// scePadReadState empties the queue scePadRead reads from: every state the menu's thread took was a packet the game never got. A game that
// reads the queue lost presses, or saw one press twice (seen on the console on 2026-12-25, a pad over Remote Play: 15 of 24 presses with
// the menu's reads, none without them). So while the game reads the menu's pad through padhook_read, the menu lives on the packets the game was given, taken
// before anything is hidden in them, and reads nothing itself.
#define PAD_SHARE_US 200000ull     // the game has not read for this long (loading, another pad): the menu reads for itself again
#define PAD_SILENT_US 1000000ull   // the game reads and gets nothing for this long: one read of our own, or a pad that is gone would stay "connected"
static PadDataRaw g_ps_last;
static volatile uint32_t g_ps_seq, g_ps_down;   // seq: odd while g_ps_last is written. down: every button seen since the menu looked, or a short press between two looks is lost
static volatile uint32_t g_ps_lost;             // a state found no way in: g_ps_last may be older than the pad, the menu reads for itself once
static volatile uint64_t g_ps_read_t, g_ps_pkt_t;   // the game's last read, and when g_ps_last was written
static uint64_t g_ps_own_t;                     // the menu's last read of its own, and how often in a row it found g_ps_last being written: its thread only
static int g_ps_busy;
static void pad_share_put(const PadDataRaw *p, int n, uint64_t now)   // the oldest packet first
{
    uint32_t down = 0;
    for (int i = 0; i < n; i++) down |= p[i].buttons;
    __atomic_or_fetch(&g_ps_down, down, __ATOMIC_ACQ_REL);
    for (int tries = 0; tries < 4; tries++) {   // another thread writes: the game never waits here
        uint32_t q = __atomic_load_n(&g_ps_seq, __ATOMIC_ACQUIRE);
        if ((q & 1u) || !__atomic_compare_exchange_n(&g_ps_seq, &q, q + 1u, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) continue;
        // The newest state stays: two threads of the game, or the game and the menu, may come here in the other order than they read. By the
        // pad's own clock, and only against a state written just now: after a new connection or rest mode that clock may start again.
        const uint64_t ts = p[n - 1].timestamp, t = __atomic_load_n(&g_ps_pkt_t, __ATOMIC_ACQUIRE);
        const int older = ts && ts < g_ps_last.timestamp && t && (int64_t)(now - t) < (int64_t)PAD_SHARE_US;
        if (!older) {
            __atomic_thread_fence(__ATOMIC_RELEASE);
            memcpy(&g_ps_last, &p[n - 1], sizeof(g_ps_last));
            __atomic_store_n(&g_ps_pkt_t, now, __ATOMIC_RELEASE);
        }
        __atomic_store_n(&g_ps_seq, q + 2u, __ATOMIC_RELEASE);
        return;
    }
    __atomic_store_n(&g_ps_lost, 1u, __ATOMIC_RELEASE);
}
static void pad_share_read(const PadDataRaw *p, int n, uint64_t now)   // a read of the game that worked, n may be 0
{
    if (n > 0) pad_share_put(p, n, now);
    __atomic_store_n(&g_ps_read_t, now, __ATOMIC_RELEASE);
}
static int pad_share_on(uint64_t now)
{
    const uint64_t t = __atomic_load_n(&g_ps_read_t, __ATOMIC_ACQUIRE);
    return t && (int64_t)(now - t) < (int64_t)PAD_SHARE_US;   // it may be newer than now
}
static void pad_share_own(const PadDataRaw *p, uint64_t now)   // a read of the menu's own that worked: the state as it is
{
    g_ps_own_t = now;
    if (pad_share_on(now)) pad_share_put(p, 1, now);
}
static int pad_share_take(PadDataRaw *out, uint64_t now)   // 0: the menu has to read for itself
{
    if (!pad_share_on(now)) return 0;
    const uint64_t t = __atomic_load_n(&g_ps_pkt_t, __ATOMIC_ACQUIRE);
    // Not the state of before a stop of the game: the menu has read since then, and the game's first reads after it may bring nothing.
    int self = !t || (int64_t)(now - t) >= (int64_t)PAD_SILENT_US || (int64_t)(t - g_ps_own_t) < 0;
    if (!self && __atomic_exchange_n(&g_ps_lost, 0u, __ATOMIC_ACQ_REL)) self = 1;
    for (int tries = 0; tries < 4 && !self; tries++) {
        const uint32_t q = __atomic_load_n(&g_ps_seq, __ATOMIC_ACQUIRE);
        if (q & 1u) continue;
        memcpy(out, &g_ps_last, sizeof(*out));
        __atomic_thread_fence(__ATOMIC_ACQUIRE);
        if (__atomic_load_n(&g_ps_seq, __ATOMIC_ACQUIRE) != q) continue;
        out->buttons |= __atomic_exchange_n(&g_ps_down, 0u, __ATOMIC_ACQ_REL);
        g_ps_busy = 0;
        return 1;
    }
    if (!self && ++g_ps_busy < 4) return -1;   // written all the time: the next look will do, the fourth reads for itself
    g_ps_busy = 0;
    __atomic_store_n(&g_ps_down, 0u, __ATOMIC_RELEASE);   // its own read is the state as it is: what was down before is in it, or over
    return 0;
}
/* end pad share core */

/* pad link core */
// For the log only: when the controller goes away and when it is there again. Players say that their DualShock stops connecting, and no log
// could tell a pad that is gone from one the game does not read. The library counts the connections of a pad in the packet (byte 0x68), so
// one that came between two looks is seen too. Two more ways to a pad that is there and does nothing: the system keeps its buttons for itself (the
// top bit, for longer than a look at its own menu takes), and the game does not read: how often it has read so far stands in every line.
#define PAD_LINK_MAX 40u          // lines in one start: a pad that comes and goes all the time does not fill the log
#define PAD_LINK_KEPT_US 2000000ull
#define PAD_LINK_KEPT_MAX 8u      // of them at most so many times "keeps its buttons": the PS button must not use up the lines of a lost pad
static uint32_t g_pl_was = ~0u, g_pl_n, g_pl_kept;   // the menu's thread only
static uint64_t g_pl_kept_t;                         // since when the system keeps them, 0 = it does not
static int pad_link(const PadDataRaw *p, uint64_t now, uint32_t states, uint32_t reads, char *t, size_t n)   // 1: t is a line for the log
{
    if (!p->connected || !(p->buttons & 0x80000000u)) g_pl_kept_t = 0;
    else if (!g_pl_kept_t) g_pl_kept_t = now;
    const int was = g_pl_was != ~0u && (g_pl_was & 2u);
    const int kept = g_pl_kept_t && now - g_pl_kept_t > PAD_LINK_KEPT_US && (was || g_pl_kept < PAD_LINK_KEPT_MAX);
    const uint32_t is = (p->connected ? 1u : 0u) | (kept ? 2u : 0u) | (uint32_t)p->tail[0x10] << 8;
    if (is == g_pl_was || g_pl_n >= PAD_LINK_MAX) return 0;
    snprintf(t, n, "controller %s, connection %u%s; the game has read state %u queue %u times%s", is & 1u ? "connected" : "GONE", (unsigned)(is >> 8),
             kept ? ", the system keeps its buttons" : "", (unsigned)states, (unsigned)reads, ++g_pl_n == PAD_LINK_MAX ? ", no more lines about it" : "");
    if (kept && !was) g_pl_kept++;
    g_pl_was = is;
    return 1;
}
/* end pad link core */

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
// 2: 'jmp rel32' and nothing but nops. Somebody was here first: seen on six consoles with 2.38-beta2, in some of their games, with a target
// 2 GB away in memory taken at run time, where the library is 48 KB long. A plugin made with the GoldHEN SDK leaves the thunk like this. Its
// jump is taken for the implementation: every read goes through that plugin as before, and never past it.
static int padhook_thunk(const uint8_t *p, uint8_t xor_modrm, int64_t *disp)
{
    const int kind = p[0] == 0xE9u ? 2 : 1, at = kind == 2 ? 1 : 3;   // at: where the distance of the jump stands
    if (kind == 1 && (p[0] != 0x31u || p[1] != xor_modrm || p[2] != 0xE9u)) return 0;
    for (int i = at + 4; i < 16; i++) if (p[i] != 0x90u) return 0;
    int32_t rel = (int32_t)((uint32_t)p[at] | ((uint32_t)p[at + 1] << 8) | ((uint32_t)p[at + 2] << 16) | ((uint32_t)p[at + 3] << 24));
    *disp = at + 4 + (int64_t)rel;
    return *disp >= 0 && *disp < 16 ? 0 : kind;   // into itself
}
/* end padhook core */
static int g_padhook_s, g_padhook_r;            // which functions are hooked: they get their bytes back when the plugin is unloaded
typedef int32_t (*PadImplState)(int32_t, void *, int32_t);            // the thunk's target: (handle, data, ext flag)
typedef int32_t (*PadImplRead)(int32_t, void *, int32_t, int32_t);    // (handle, data, count, ext flag)
static uintptr_t g_padimpl_s, g_padimpl_r;      // set when the function was a thunk: called directly, no trampoline
static uint8_t g_padsave_s[16], g_padsave_r[16];   // the bytes that were there, put back at unload
static volatile uint64_t g_pad_read_first, g_pad_read_t;   // the first and the last read of the game that came through a hook, of any pad

/* pad turn core */
// A title that runs on six cores does not give its threads core 6 (0x80020001, 71 of 519 starts of 2.38-beta2): the menu's thread stays on a
// core of the game. There two readers may stop each other for good. The library waits for a reader that is inside without giving the core
// away, and that reader was put aside for the one that waits: ours for the game's or the game's for ours, whoever has the better priority.
// So in such a title, and in no other:
// - While the game reads its pad through our hooks, by either call, the menu lives on what the game was given (pad share core).
// - For a read of its own the thread takes the best priority a title can ask for: no reader of the game gets this core while ours is inside.
//   Is that refused, there are no reads of its own.
// - With that priority it looks whether a thread of the game is inside: it may have been put aside for ours. Then not now: the sleep until the
//   next look gives the core back.
// Without our hooks nobody knows where the game's threads are: the menu reads as it did, and the log says so. The same for a game that calls
// the Ext twins, they are not hooked.
#define PAD_TURN_PRIO 256
static int g_pad_turns;            // 1: core 6 was refused, and the game's reads come through our hooks
static int32_t g_pad_prio = -1;    // the thread's own priority, -1 = not known: it could not be given back
static void pad_turn_init(int32_t core)   // the menu's thread, before its first look. core: what the system said to core 6
{
    if (core == 0) return;
    g_pad_turns = g_padhook_s && g_padhook_r;
    if (!g_pad_turns) { lg("pad poll: on a core of the game, whose reads are not seen: the two may stop each other\n"); return; }
    if (scePthreadGetprio(scePthreadSelf(), &g_pad_prio) != 0) g_pad_prio = -1;
    const int32_t up = g_pad_prio < 0 ? -1 : scePthreadSetprio(scePthreadSelf(), PAD_TURN_PRIO);   // tried once here, for the log
    if (up == 0) scePthreadSetprio(scePthreadSelf(), g_pad_prio);
    lg("pad poll: on a core of the game: no read of its own while the game reads, priority %d to %d for the others: 0x%08x\n", (int)g_pad_prio, PAD_TURN_PRIO, (unsigned)up);
}
static int pad_turn_take(void)   // 1: read now, then pad_turn_give. 0: not now
{
    if (!g_pad_turns) return 1;
    if (g_pad_prio < 0 || scePthreadSetprio(scePthreadSelf(), PAD_TURN_PRIO) != 0) return 0;
    for (int i = 0; i < HOOK_GUARD_SLOTS; i++) {
        if (!__atomic_load_n(&g_in_pad_tid[i], __ATOMIC_ACQUIRE)) continue;
        scePthreadSetprio(scePthreadSelf(), g_pad_prio);
        return 0;
    }
    return 1;
}
static void pad_turn_give(void)
{
    if (g_pad_turns) scePthreadSetprio(scePthreadSelf(), g_pad_prio);
}
/* end pad turn core */

// A read of the game. Test builds: the real pad is recorded before anything is taken out of it, and a replayed route replaces it after:
// the menu always works from the real pad, never from a route.
static void pad_game_read(int32_t handle, PadDataRaw *pkts, int count)
{
    const uint64_t now = sceKernelGetProcessTime();
    if (!g_pad_read_first) g_pad_read_first = now;
    __atomic_store_n(&g_pad_read_t, now, __ATOMIC_RELEASE);
    REM_REC(handle, pkts, count);
    if (g_padhook_s && g_padhook_r && handle == g_pad_menu_h) {
        __atomic_store_n(&g_pad_game_t, now, __ATOMIC_RELEASE);
        pad_keep(pkts, count, now);
    } else if (now - g_pad_game_t > 2000000ull && now > g_pad_game_t) g_pad_game_t = 0;   // it has gone over to another handle: the menu says so again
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
            const uint64_t t = sceKernelGetProcessTime();
            if (g_pad_turns && handle == g_pad_menu_h) __atomic_store_n(&g_ps_read_t, t, __ATOMIC_RELEASE);   // pad turn core: the menu lives on states too
            if (handle == g_pad_menu_h && pad_share_on(t)) pad_share_put((const PadDataRaw *)data, 1, t);   // a game with both calls empties the queue itself: this is the newest state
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
        if (r >= 0 && data && handle == g_pad_menu_h) pad_share_read((const PadDataRaw *)data, r > 64 ? 64 : r, sceKernelGetProcessTime());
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
    const int kind = fn ? padhook_thunk((const uint8_t *)fn, xor_modrm, &disp) : 0;
    if (kind) {
        // the whole 16-byte thunk becomes a jump to the hook; the hook calls the implementation itself
        if (sceKernelMprotect((void *)fn, 16, VM_PROT_ALL) != 0) { snprintf(why, whyn, "the thunk cannot be made writable"); return 0; }
        memcpy(save, (const void *)fn, 16);
        *impl = (uintptr_t)((int64_t)fn + disp);
        vcfg_write_pi14_jump((void *)fn, (uint64_t)(uintptr_t)hk, 16);
        snprintf(why, whyn, kind == 2 ? "another plugin's jump, it is called at %+lld" : "thunk, implementation at %+lld, no trampoline", (long long)disp);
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
    const uint64_t last = __atomic_load_n(&g_pad_read_t, __ATOMIC_ACQUIRE);
    if (g_pad_tries > 0 && !last && sceKernelGetProcessTime() > PAD_UNREAD_US) {   // the game stands somewhere without its pad: the hook has not run once, so whatever ends this start is not its fault
        pad_note(g_pad_tries - 1);
        g_pad_tries = -1;
    }
    if (g_pad_tries < 0 || !last || last - g_pad_read_first < PAD_HOLDS_US) return;
    g_pad_tries = -1;
    pad_note(-1);
}
/* end pad note core */
// Can this function be taken? Nothing is written: its first bytes can be read, are of a form padhook_try knows, and their page opens.
static int padhook_fit(uintptr_t fn, uint8_t xor_modrm, char *hex, char *why, size_t whyn)
{
    int64_t disp = 0;
    size_t len = 0, at = 0;
    snprintf(why, whyn, "not resolved or not readable");
    if (!fn || !vcfg_va_readable(fn, 32)) return 0;
    padhook_hex(fn, hex, 36);
    const int kind = padhook_thunk((const uint8_t *)fn, xor_modrm, &disp);
    if (kind == 2 && !vcfg_va_readable((uintptr_t)((int64_t)fn + disp), 14)) { snprintf(why, whyn, "another plugin's jump, to nowhere"); return 0; }
    const int bad = kind ? 0 : padhook_prologue_bad((const uint8_t *)fn, 14, &len, &at);
    snprintf(why, whyn, bad ? "not a form that can be taken, reason %d at +%u" : "fits", bad, (unsigned)at);
    if (bad) return 0;
    if (sceKernelMprotect((void *)fn, 32, VM_PROT_ALL) == 0) return 1;
    snprintf(why, whyn, "its page cannot be made writable");
    return 0;
}
// plugin_load, right after the other hooks: the game has not started reading the pad yet, so no thread runs the first bytes of these
// functions while they are rewritten. No lg() here: its file needs the C library, which is not ready yet (boot_stage.h)
static void padhook_install(void)
{
    uintptr_t fs = (uintptr_t)scePadReadState, fr = (uintptr_t)scePadRead;
    char hs[36] = "(none)", hr[36] = "(none)", ws[64], wr[64];
    // both or none: with one of them a game that uses the other sees half of what is pressed, and the menu could not tell
    const int fit = padhook_fit(fs, 0xD2u, hs, ws, sizeof(ws)) & padhook_fit(fr, 0xC9u, hr, wr, sizeof(wr));
    if (!fit) {   // nothing was touched, so it is no start that counts. In the start's own file: how the library begins on a firmware not seen yet
        STAGE("PADHOOK: REFUSED scePadReadState (%s) scePadRead (%s); first bytes: ReadState %s Read %s", ws, wr, hs, hr);
        return;
    }
    if (!padhook_may()) return;
    g_padhook_s = padhook_try(&Detour_scePadReadState, fs, (void *)&padhook_read_state, "scePadReadState", ws, sizeof(ws), 0xD2u, &g_padimpl_s, g_padsave_s);
    if (g_padhook_s) g_padhook_r = padhook_try(&Detour_scePadRead, fr, (void *)&padhook_read, "scePadRead", wr, sizeof(wr), 0xC9u, &g_padimpl_r, g_padsave_r);
    else if (g_pad_tries > 0) pad_note(g_pad_tries - 1);
    if (g_padhook_s && g_padhook_r)
        STAGE("PADHOOK: hooked scePadReadState (%s) scePadRead (%s): presses in the menu are not the game's (\"0\" in pad_hook: off); "
           "first bytes were ReadState %s Read %s", ws, wr, hs, hr);
    else STAGE("PADHOOK: REFUSED%s scePadReadState (%s) scePadRead (%s)", g_padhook_s ? " in half" : "", ws, g_padhook_s ? wr : "not tried");
}
// The bytes that were there go back. Another plugin's jump only over our own: when that plugin was unloaded before us it has put the library's
// bytes there, and its jump would lead into memory that is gone. When it has written its jump again, there is nothing to do. Both leave
// a whole jump in the first 7 bytes, so what stays of ours behind them is never run.
static void padhook_back(uintptr_t fn, const void *hk, const uint8_t *save)
{
    uint8_t ours[12] = { 0x48u, 0xB8u, [10] = 0xFFu, [11] = 0xE0u };   // vcfg_write_pi14_jump
    const uint64_t dst = (uint64_t)(uintptr_t)hk;
    memcpy(ours + 2, &dst, 8);
    if (save[0] == 0xE9u && memcmp((const void *)fn, ours, sizeof(ours)) != 0) return;
    memcpy((void *)fn, save, 16);
}
static void padhook_remove(void)   // plugin_unload: the pad library must not keep a jump into a plugin that is going away
{
    if (g_padhook_s) { if (g_padimpl_s) padhook_back((uintptr_t)scePadReadState, (void *)&padhook_read_state, g_padsave_s); else UNHOOK(scePadReadState); g_padhook_s = 0; }
    if (g_padhook_r) { if (g_padimpl_r) padhook_back((uintptr_t)scePadRead, (void *)&padhook_read, g_padsave_r); else UNHOOK(scePadRead); g_padhook_r = 0; }
}
