// NEOMAP (feat120 CAP2, experiment): "is this a Pro?" answered with yes at ONE place of the game. Some games limit
// themselves to 30 on the base console only and run free on a Pro, on a path of their own developers with a variable
// frame time. Told "Pro" everywhere they would also take the Pro's sizes, memory and shader choices, which a base console
// cannot serve; so every other place, and this plugin, keep the truth.
// Off by default, both read once in plugin_load (the game has not run yet):
//   LOG_DIR/neomap            census: the places of the game's code that ask, into the boot log, and which of them look like
//                             the limit of the frame rate; in the running game how often each asks and on which thread
//   LOG_DIR/uncap "neo <k>"   (or "neo <k>,<k>") the places with these numbers get a yes. Nothing on a real Pro
//   LOG_DIR/uncap "neo v<k>"  the same for a reader. Most games ask once and keep the answer in a variable of the image: then
//                             the call is one place for everything, and what counts are the instructions that read the
//                             variable, and the callers of a function that only returns it
//   LOG_DIR/uncap "ps5"       another question, "is this a PS5?": a game with a 60 fps mode for that console only asks it, and has
//                             the mode in its PS4 code. The game's import slot gets a function that says yes, so every place
//                             of its executable does. The system, this plugin and other modules of the game keep the truth.
//                             The census counts its places as well (ps5-call); "neo <k>" answers one of them
// The numbers come from the image, not from the run, so they are the same in every start: by address; behind them, for a
// place whose function only hands the answer on, the callers of that function by address, and so on.
// The place itself is changed: the instruction becomes one of the same length with the answer in it. The census leads a
// place over a counter in memory near the image. A counter in the import slot as well shows calls the scan did not find.
#pragma once
/* neomap core (pure: tools/tests/test_neomap.py compiles it on the PC, behind the cores of render_scale.h and game_imports.h) */
#define NEO_MAX 1024
enum { NEO_CALL = 1,   // e8: 5 bytes
       NEO_CALLM,      // ff 15: 6 bytes
       NEO_TAIL,       // e9: the last thing its function does
       NEO_REF,        // the address is taken, or a conditional jump: listed, cannot be answered here
       // readers of the variable that keeps the answer
       NEO_VCMP,       // cmp [rip + v], imm8
       NEO_VTEST,      // test byte [rip + v], imm8
       NEO_VLOAD,      // movzx r32, byte [rip + v] / mov r32, [rip + v] / mov r8, [rip + v]
       NEO_VREF };     // something else: listed only
typedef struct {
    uintptr_t at;       // the first byte of the instruction
    uint8_t fn;         // which question (k_neo_fn)
    uint8_t kind, len;  // len = of the instruction
    uint8_t yes;        // what "this is a Pro" is here: 0 when something in between turns the answer round
    int16_t via;        // the place whose function this one calls, -1 = none; a reader: the call that fills the variable
} NeoSite;
typedef struct { NeoSite s[NEO_MAX]; uint32_t n, dropped; } NeoMap;

static void neo_add(NeoMap *m, uint32_t from, uintptr_t at, int fn, int kind, int yes, int via)   // sorted by address from number from on
{
    const uint8_t *in = (const uint8_t *)at;
    const size_t x = in[0] == 0x44u;
    const size_t len = kind == NEO_VLOAD ? x + (in[x] == 0x0Fu) + 6u : kind == NEO_CALL || kind == NEO_TAIL ? 5u : kind == NEO_CALLM || kind == NEO_VREF ? 6u : 7u;
    uint32_t i = m->n;
    if (m->n >= NEO_MAX) { m->dropped++; return; }
    while (i > from && m->s[i - 1u].at > at) { m->s[i] = m->s[i - 1u]; i--; }
    if (i > from && m->s[i - 1u].at == at) { memmove(&m->s[i], &m->s[i + 1u], (m->n - i) * sizeof(NeoSite)); return; }
    m->s[i] = (NeoSite){ at, (uint8_t)fn, (uint8_t)kind, (uint8_t)len, (uint8_t)yes, (int16_t)via };
    m->n++;
}
// Behind the call of a function that asks and returns the answer, as it is or as a bool. -1 = it does something else with
// it; else what its caller gets on a Pro. p has 48 readable bytes.
static int neo_returns(const uint8_t *p)
{
    int yes = 1, one = p[0] == 0x83u && p[1] == 0xF8u && p[2] == 1u;                   // cmp eax, 1
    if (one || (p[0] == 0x85u && p[1] == 0xC0u)) {                                     // test eax, eax
        p += one ? 3 : 2;
        if (p[0] != 0x0Fu || (p[1] & 0xFEu) != 0x94u || p[2] != 0xC0u) return -1;      // sete al, setne al
        yes = (p[1] == 0x95u) != one;
        p += 3;
        if (p[0] == 0x0Fu && p[1] == 0xB6u && p[2] == 0xC0u) p += 3;                   // movzx eax, al
    }
    for (int i = 0; i < 9; i++) {
        if (*p == 0xC3u) return yes;
        if ((*p & 0xF8u) == 0x58u) p++;                                                // pop
        else if (*p == 0x41u && (p[1] & 0xF8u) == 0x58u) p += 2;
        else if (*p == 0x48u && p[1] == 0x83u && p[2] == 0xC4u) p += 4;                // add rsp
        else return -1;
    }
    return -1;
}
// The callers of the function around place k, when it only hands the answer on. Its start = the nearest call target in the
// NEO_BACK bytes up to the place that looks like one, with no other function beginning behind it. (A function that keeps
// the answer in a guarded static has the whole first run in front of the place that returns it: 0x3c bytes and more.)
#define NEO_BACK 256u
static void neo_callers(NeoMap *m, uint32_t k, uint32_t from, const uint8_t *lo, const uint8_t *hi)
{
    const NeoSite s = m->s[k];
    const uint8_t *in = (const uint8_t *)s.at, *p;
    int yes = s.kind == NEO_TAIL ? 1 : hi - in >= 64 ? neo_returns(in + s.len) : -1;
    uintptr_t start = 0;
    if (s.kind == NEO_REF || s.kind == NEO_VREF || yes < 0 || in - lo < (ptrdiff_t)NEO_BACK) return;
    if (s.kind == NEO_VLOAD && (in[0] == 0x44u || (in[s.len - 5u] & 0x38u))) return;   // not into eax / al
    if (!s.yes) yes = !yes;
    for (int pass = 0; pass < 2; pass++) {
        for (p = lo; (p = gi_rel(p, hi, s.at - NEO_BACK + 1u, NEO_BACK)) != 0; p++) {
            uintptr_t t = gi_to(p);
            const uint8_t *f = (const uint8_t *)t;
            if (p == lo || (p[-1] != 0xE8u && p[-1] != 0xE9u) || (t != s.at && f[0] != 0x55u && f[0] != 0x50u && !(f[0] == 0x48u && f[1] == 0x83u && f[2] == 0xECu))) continue;
            if (pass == 0) { if (p[-1] == 0xE8u && t > start) start = t; }
            else if (t == start) neo_add(m, from, (uintptr_t)p - 1u, s.fn, p[-1] == 0xE8u ? NEO_CALL : NEO_TAIL, yes, (int)k);
        }
        if (!start) return;
        for (uintptr_t a = (start + 16u) & ~(uintptr_t)15; a < s.at; a += 16u) {
            const uint8_t *f = (const uint8_t *)a;
            if (f[0] == 0x55u && (f[-1] == 0x90u || f[-1] == 0xCCu || f[-1] == 0xC3u || f[-1] == 0u)) return;   // the place is in the next function
        }
    }
}
static void neo_levels(NeoMap *m, uint32_t first, const uint8_t *lo, const uint8_t *hi)   // callers, and callers of those
{
    for (int level = 0; level < 3; level++) {
        const uint32_t end = m->n;
        for (uint32_t k = first; k < end; k++) neo_callers(m, k, end, lo, hi);
        first = end;
    }
}
static void neo_sites(NeoMap *m, int fn, uintptr_t slot, const uint8_t *lo, const uint8_t *hi)
{
    const uint32_t first = m->n;
    const uint8_t *p, *q;
    for (p = lo; (p = gi_rel(p, hi, slot, 1u)) != 0; p++) {
        if (p - lo < 3) continue;
        if (p[-2] == 0xFFu && p[-1] == 0x15u) neo_add(m, first, (uintptr_t)p - 2u, fn, NEO_CALLM, 1, -1);
        else if ((p[-3] & 0xFBu) == 0x48u && p[-2] == 0x8Bu && (p[-1] & 0xC7u) == 5u) neo_add(m, first, (uintptr_t)p - 3u, fn, NEO_REF, 1, -1);
        if (p[-2] != 0xFFu || p[-1] != 0x25u) continue;
        for (q = lo; (q = gi_rel(q, hi, (uintptr_t)p - 2u, 1u)) != 0; q++) {   // the stub's users
            if (q - lo < 3) continue;
            int kind = q[-1] == 0xE8u ? NEO_CALL : q[-1] == 0xE9u ? NEO_TAIL : 0;
            if (kind) neo_add(m, first, (uintptr_t)q - 1u, fn, kind, 1, -1);
            else if (q[-2] == 0x0Fu && (q[-1] & 0xF0u) == 0x80u) neo_add(m, first, (uintptr_t)q - 2u, fn, NEO_REF, 1, -1);
            else if ((q[-3] & 0xFBu) == 0x48u && q[-2] == 0x8Du && (q[-1] & 0xC7u) == 5u) neo_add(m, first, (uintptr_t)q - 3u, fn, NEO_REF, 1, -1);
        }
    }
    neo_levels(m, first, lo, hi);
}
// Behind the call of place that keeps the answer: the variable of the image it goes to, 0 = none seen. p has 56 readable
// bytes. Read instruction by instruction, a handful of plain ones: the answer or a bool of it, moved between registers; the
// guard of a static ("xor ecx, ecx; test eax, eax; lea rdi, guard; setne cl; mov [v], ecx; call release") is such code
// up to the store; or "if (Pro) variable = constant". *yes = what the variable holds on a Pro.
static uintptr_t neo_store(const uint8_t *p, int *yes)
{
    int reg = 0, asked = 0, one = 0;   // the register with the answer; the flags are of its comparison (with 1)
    *yes = 1;
    for (const uint8_t *q = p; q < p + 44; ) {
        const uint32_t x = (*q & 0xF0u) == 0x40u, rex = x ? *q : 0u;
        const uint8_t *o = q + x;
        const uint32_t two = o[0] == 0x0Fu, md = o[1u + two];
        const int rm = (int)((md & 7u) | (rex & 1u) << 3), r = (int)((md >> 3 & 7u) | (rex >> 2 & 1u) << 3), regs = md >= 0xC0u, var = (md & 0xC7u) == 5u;
        if (o[0] == 0x85u && regs && rm == reg && r == reg) { asked = 1; one = 0; q = o + 2; }                    // test reg, reg
        else if (o[0] == 0x83u && regs && (md & 0x38u) == 0x38u && rm == reg && o[2] <= 1u) { asked = 1; one = o[2]; q = o + 3; }   // cmp reg, 0 / 1
        else if (o[0] == 0x31u && regs && rm == r && r != reg) { asked = 0; q = o + 2; }                          // xor r, r
        else if (o[0] == 0x8Du && var && r != reg) q = o + 6;                                                     // lea
        else if (two && (o[1] & 0xFEu) == 0x94u && asked) {                                                       // sete, setne
            *yes = (o[1] == 0x95u) != one;
            if (var) return gi_to(o + 3);
            if (!regs || (!x && rm > 3)) return 0;
            reg = rm; asked = 0; q = o + 3;
        } else if (two && o[1] == 0xB6u && regs && rm == reg) { reg = r; q = o + 3; }                             // movzx
        else if ((o[0] == 0x88u || o[0] == 0x89u) && var && r == reg) return gi_to(o + 2);                        // the store
        else if (o[0] == 0x89u && regs && r == reg) { reg = rm; q = o + 2; }                                      // mov r, reg
        else if (asked && !x && (o[0] & 0xFEu) == 0x74u) {                                                        // a branch over the store of a constant
            const uint32_t imm = o[1] == 7u && o[2] == 0xC6u ? 1u : o[1] == 10u && o[2] == 0xC7u ? 4u : 0u;
            if (!imm || o[3] != 5u || o[8] > 1u) return 0;
            *yes = ((o[0] == 0x74u) != one) == (o[8] == 1u);
            return gi_to(o + 4) + imm;
        } else return 0;
    }
    return 0;
}
// Every instruction of the code that reads the variable, by address, into m from number m->n on; then the callers of a
// function that only returns it. *writers = the instructions that write it, *others = distances to it with an instruction
// this does not know in front (or no instruction).
static void neo_readers(NeoMap *m, uintptr_t var, int fn, int yes, int via, const uint8_t *lo, const uint8_t *hi, uint32_t *writers, uint32_t *others)
{
    const uint32_t first = m->n;
    *writers = *others = 0;
    for (const uint8_t *p = lo; (p = gi_rel(p, hi, var - 4u, 8u)) != 0; p++) {
        const uintptr_t imm = var - gi_to(p);   // the bytes of the instruction behind the distance
        const uint8_t *op = p - 2;
        if (p - lo < 4 || p + 8 > hi || (imm != 0u && imm != 1u && imm != 4u)) continue;
        const int ext = (p[-1] & 0x38u) != 0, rip = (p[-1] & 0xC7u) == 5u;
        if (rip && imm == 1u && (op[0] == 0x80u || op[0] == 0x83u) && p[-1] == 0x3Du) neo_add(m, first, (uintptr_t)op, fn, NEO_VCMP, yes, via);
        else if (rip && imm == 1u && op[0] == 0xF6u && !ext) neo_add(m, first, (uintptr_t)op, fn, (p[4] & 1u) ? NEO_VTEST : NEO_VREF, yes, via);
        else if (rip && ((imm == 1u && op[0] == 0xC6u) || (imm == 4u && op[0] == 0xC7u) || (imm == 0u && (op[0] == 0x88u || op[0] == 0x89u)) ||
                         (imm == 0u && op[-1] == 0x0Fu && (op[0] & 0xF0u) == 0x90u))) ++*writers;
        else if (rip && imm == 0u && ((op[-1] == 0x0Fu && op[0] == 0xB6u && (op[-2] == 0x48u || op[-2] == 0x4Cu || op[-2] == 0x66u)) || (op[0] == 0x8Bu && (op[-1] == 0x66u || op[-1] == 0x0Fu))))
            neo_add(m, first, (uintptr_t)op, fn, NEO_VREF, yes, via);   // 64 or 16 bits, or a jump: the prefix would stay in front of the answer and make another instruction of it
        else if (rip && imm == 0u && op[-1] == 0x0Fu && op[0] == 0xB6u) neo_add(m, first, (uintptr_t)op - 1u - (op[-2] == 0x44u), fn, NEO_VLOAD, yes, via);
        else if (rip && imm == 0u && op[0] == 0x8Bu && (op[-1] & 0xF8u) != 0x48u) neo_add(m, first, (uintptr_t)op - (op[-1] == 0x44u), fn, NEO_VLOAD, yes, via);
        else if (rip && imm == 0u && op[0] == 0x8Au && (op[-1] & 0xF0u) != 0x40u) neo_add(m, first, (uintptr_t)op, fn, NEO_VLOAD, yes, via);
        else if (rip && imm == 0u && ((op[0] >= 0x38u && op[0] <= 0x3Bu) || op[0] == 0x84u || op[0] == 0x85u || op[0] == 0x8Au || op[0] == 0x8Bu)) neo_add(m, first, (uintptr_t)op, fn, NEO_VREF, yes, via);
        else ++*others;
    }
    neo_levels(m, first, lo, hi);
}
// The bytes that answer place s, as long as the instruction there; for a jump at a function's end the answer and the
// return. 0 = cannot be answered. b has 8 bytes.
static size_t neo_answer(const NeoSite *s, uint8_t *b)
{
    static const uint8_t tail[2][5] = { { 0x31, 0xC0, 0xC3, 0x90, 0x90 },     // xor eax, eax; ret
                                        { 0x31, 0xC0, 0xFF, 0xC0, 0xC3 } };   // xor eax, eax; inc eax; ret
    static const uint8_t nonzero[7] = { 0x48, 0x85, 0xE4, 0x0F, 0x1F, 0x40, 0x00 };   // test rsp, rsp; nop
    const uint8_t *in = (const uint8_t *)s->at;
    const uint8_t yes = s->yes & 1u;
    if (s->kind == NEO_REF || s->kind == NEO_VREF) return 0;
    if (s->kind == NEO_TAIL) { memcpy(b, tail[yes], 5); return 5; }
    if (s->kind == NEO_VCMP || s->kind == NEO_VTEST) {
        memcpy(b, in, 7);
        if (s->kind == NEO_VTEST) { if (yes) memcpy(b, nonzero, 7); else b[6] = 0; }
        else if (in[6] > 1u) return 0;
        else b[6] = in[6] == yes ? !yes : 0xFFu;   // the variable holds !yes: equal where a Pro would be equal
        return 7;
    }
    memset(b, 0x90, 8);
    if (s->kind == NEO_VLOAD) {
        const uint32_t x = in[0] == 0x44u, two = in[x] == 0x0Fu, reg = in[x + 1u + two] >> 3 & 7u;   // prefix, opcode length
        if (x) *b++ = 0x41u;
        if (in[x] == 0x8Au) { b[0] = (uint8_t)(0xB0u + reg); b[1] = yes; return s->len; }            // mov r8, imm8
        b[0] = (uint8_t)(0xB8u + reg);                                                                // mov r32, imm32
    } else b[0] = 0xB8u;                                                                              // mov eax, imm32
    b[1] = yes; b[2] = b[3] = b[4] = 0;
    return s->len;
}
// The counter of place s. in = the bytes for the place, as long as its instruction: a jump or a call to t. There: count, note
// the thread, with every register, the flags and the 128 bytes below the stack pointer as they were; then what the place
// did. to = where a call through a slot goes. Returns the bytes written at t (at most NEO_THUNK), 0 = not counted.
typedef struct { volatile uint32_t n; uint32_t first; volatile uint64_t thr; } NeoCount;   // first: flip + 1, the io thread's
#define NEO_THUNK 64u
#define NEO_STR_(...) #__VA_ARGS__
#define NEO_STR(...) NEO_STR_(__VA_ARGS__)
#ifndef NEO_SELF
#define NEO_SELF 0x64, 0x48, 0x8B, 0x04, 0x25, 0x10, 0x00, 0x00, 0x00   // mov rax, fs:[0x10] = scePthreadSelf() (neo_boot compares)
#endif
static size_t neo_thunk(const NeoSite *s, uintptr_t to, const NeoCount *c, uint8_t *t, uint8_t *b)
{
    static const uint8_t head[40] = { 0x48, 0x8D, 0x64, 0x24, 0x80, 0x9C, 0x50,          // lea rsp, [rsp - 128]; pushfq; push rax
                                      0xF0, 0xFF, 0x05, 0, 0, 0, 0, NEO_SELF,            // lock inc [n]
                                      0x48, 0x89, 0x05, 0, 0, 0, 0, 0x58, 0x9D,          // mov [thr], rax; pop rax; popfq
                                      0x48, 0x8D, 0xA4, 0x24, 0x80, 0, 0, 0 };           // lea rsp, [rsp + 128]
    const uint8_t *in = (const uint8_t *)s->at;
    const intptr_t far = (intptr_t)(s->at - (uintptr_t)t);
    size_t n = sizeof(head);
    int32_t d;
    if (s->kind == NEO_REF || s->kind == NEO_VREF || far > 0x7F000000 || far < -0x7F000000) return 0;
    memcpy(t, head, n);
    d = (int32_t)((uintptr_t)&c->n - ((uintptr_t)t + 14u)); memcpy(t + 10, &d, 4);
    d = (int32_t)((uintptr_t)&c->thr - ((uintptr_t)t + 30u)); memcpy(t + 26, &d, 4);
    memset(b, 0x90, 8);
    d = (int32_t)((uintptr_t)t - (s->at + 5u)); memcpy(b + 1, &d, 4);
    if (s->kind >= NEO_VCMP) {                                                       // the instruction itself, then back
        const size_t at = s->len - (s->kind == NEO_VLOAD ? 4u : 5u);                  // of the distance in it
        const uintptr_t v = gi_to(in + at) - (uintptr_t)(t + n + at + 4u);
        if ((uintptr_t)((intptr_t)v + 0x7FFF0000) > 0xFFFE0000u) return 0;
        memcpy(t + n, in, s->len);
        d = (int32_t)v; memcpy(t + n + at, &d, 4);
        n += s->len;
        b[0] = t[n] = 0xE9u;
        d = (int32_t)(s->at + s->len - ((uintptr_t)t + n + 5u)); memcpy(t + n + 1, &d, 4);
        return n + 5u;
    }
    static const uint8_t jmp[6] = { 0xFF, 0x25, 0, 0, 0, 0 };                         // jmp [rip]: the address follows
    if (s->kind != NEO_CALLM) to = gi_to(in + 1);
    b[0] = s->kind == NEO_TAIL ? 0xE9u : 0xE8u;
    memcpy(t + n, jmp, 6); memcpy(t + n + 6, &to, 8);
    return n + 14u;
}
// What the game does with the answer, from the bytes behind the place: 1 = keeps it as a flag, 2 = branches, 3 = picks one of
// two numbers, 0 = not seen. Bytes, not instructions: a hint for the order of the list only.
static int neo_shape(const uint8_t *p)
{
    for (int i = 0; i < 16; i++) {
        if (p[i] == 0x0Fu && (p[i + 1] & 0xFEu) == 0x94u) return 1;
        if ((p[i] & 0xFEu) == 0x74u || (p[i] == 0x0Fu && (p[i + 1] & 0xFEu) == 0x84u)) return 2;
        if (p[i] == 0x0Fu && (p[i + 1] & 0xFEu) == 0x44u) return 3;
    }
    return 0;
}
// THE LIMIT OF THE FRAME RATE. A game can set it up once, so the number of calls does not find it; the code around the place
// does. Within NEO_NEAR bytes in the same function: a frame time, a clock that is read, a frame rate. Not to be tried: a
// function that names a picture larger than 1080p, opens the video output or registers its buffers (there the answer picks
// what a base console cannot show), and a place that answers for others (the whole game would take the Pro's memory).
#define NEO_NEAR 0x400u
#define NEO_FUNC 0x8000u    // no function is searched further than this
enum { NEO_TIME = 1, NEO_CLOCK = 2, NEO_RATE = 4 };
enum { NEO_SIZE = 1, NEO_VIDEO = 2, NEO_ALL = 4 };
enum { NEO_ASKS = 3, NEO_I_DLSYM = 3, NEO_I_CLOCK = 4, NEO_I_VIDEO = 11, NEO_IMPS = 13 };   // GiImp: the questions, the search by name, the clocks, the video output
static void neo_func(uintptr_t at, uintptr_t lo, uintptr_t hi, uintptr_t *from, uintptr_t *to)   // from one "push rbp; mov rbp, rsp" to the next
{
    uintptr_t a = at & ~(uintptr_t)15, e = a + 16u;
    while (a >= lo + 16u && at - a < NEO_FUNC && rs_u32((const uint8_t *)a) != 0xE5894855u) a -= 16u;
    while (e + 16u <= hi && e - at < NEO_FUNC && rs_u32((const uint8_t *)e) != 0xE5894855u) e += 16u;
    *from = a; *to = e;
}
static int neo_import(const uint8_t *p, uintptr_t lo, uintptr_t hi, const GiImp *im)   // which one a call at p ends in, -1 = none
{
    uintptr_t t = gi_to(p + 1);
    if (p[0] == 0xFFu && p[1] == 0x15u) t = gi_to(p + 2);
    else if ((p[0] & 0xFEu) != 0xE8u || t < lo || t + 6u > hi || ((const uint8_t *)t)[0] != 0xFFu || ((const uint8_t *)t)[1] != 0x25u) return -1;
    else t = gi_to((const uint8_t *)t + 2);
    for (int i = 0; i < NEO_IMPS; i++) if (im[i].slot && im[i].slot == t) return i;
    return -1;
}
static int neo_imm(const uint8_t *p, const uint8_t *lo)   // p = the number of a mov, or the upper half of a mov r64, imm64
{
    return rs_mov_imm(p, lo) || (p >= lo + 6 && (p[-5] & 0xF8u) == 0xB8u && (p[-6] & 0xFEu) == 0x48u);
}
// The kinds of evidence. *near = distance of the nearest, *num = the nearest number, 0 = none.
static uint32_t neo_clue(uintptr_t at, uintptr_t lo, uintptr_t hi, const GiImp *im, int (*inside)(uintptr_t va, size_t len), uint32_t *near, const char **num)
{
    static const struct { uint32_t v; const char *name; } k[] = {
        { 0x41F00000u, "30.0" }, { 0x42700000u, "60.0" }, { 0x3D088889u, "1/30" }, { 0x3C888889u, "1/60" }, { 0x42055555u, "33.33" },
        { 0x41855555u, "16.67" }, { 0x3D088888u, "1/30" }, { 0x3C888888u, "1/60" }, { 0x3D08872Bu, "0.03333" }, { 0x3D072B02u, "0.033" },
        { 33333u, "33333" }, { 33366u, "33366" }, { 33367u, "33367" }, { 16666u, "16666" }, { 16667u, "16667" }, { 16683u, "16683" } };
    uintptr_t from, to;
    uint32_t what = 0, dnum = NEO_NEAR + 1u;
    neo_func(at, lo, hi, &from, &to);
    *near = dnum; *num = 0;
    for (uintptr_t a = at - from > NEO_NEAR ? at - NEO_NEAR : from; a < at + NEO_NEAR && a + 8u <= to; a++) {
        const uint8_t *p = (const uint8_t *)a;
        const uintptr_t t = gi_to(p);
        const uint32_t v = rs_u32(p), w = !(t & 3u) && inside(t, 4) ? rs_u32((const uint8_t *)t) : 0u, d = (uint32_t)(a > at ? a - at : at - a);
        const int c = neo_import(p, lo, hi, im);
        uint32_t is = c >= NEO_I_CLOCK && c < NEO_I_VIDEO ? NEO_CLOCK : 0u;
        for (size_t i = 0; i < sizeof(k) / sizeof(k[0]); i++) {
            if (w != k[i].v && (v != k[i].v || (i < 2u && !neo_imm(p, (const uint8_t *)lo)))) continue;   // 00 00 F0 41 is found across two instructions as well
            is |= i < 2u ? NEO_RATE : NEO_TIME;
            if (d < dnum) { dnum = d; *num = k[i].name; }
        }
        what |= is;
        if (is && d < *near) *near = d;
    }
    return what;
}
static uint32_t neo_bar(uintptr_t at, uintptr_t lo, uintptr_t hi, const GiImp *im)   // why the place is not to be tried, 0 = nothing seen
{
    static const uint16_t big[4][2] = { { 3840, 2160 }, { 3200, 1800 }, { 2560, 1440 }, { 1920, 2160 } };   // the last: 3840x2160 by halves (checkerboard)
    uintptr_t from, to;
    uint32_t bar = 0;
    neo_func(at, lo, hi, &from, &to);
    for (; from + 8u <= to; from++) {
        const uint32_t v = rs_u32((const uint8_t *)from);
        for (int i = 0; i < 4; i++) for (uintptr_t h = from; v == big[i][0] && h + 4u <= to && h < from + 32u; h++) if (rs_u32((const uint8_t *)h) == big[i][1]) bar |= NEO_SIZE;
        if (neo_import((const uint8_t *)from, lo, hi, im) >= NEO_I_VIDEO) bar |= NEO_VIDEO;
    }
    return bar;   // the width with its height behind it: one of them alone is an offset as well
}
static uint32_t neo_rank(uint32_t what, uint32_t near)   // more kinds first, then the nearer one; 0 = no evidence
{
    return what ? ((3u - (what & 1u) - (what >> 1 & 1u) - (what >> 2)) << 12) + near + 1u : 0u;
}
static int neo_for_all(const NeoMap *calls, const NeoMap *readers, uint32_t i)   // place i (the calls, then the readers): others get their answer from it
{
    const int r = i >= calls->n, k = (int)(r ? i - calls->n : i);
    int yes;
    if (!r && (calls->s[k].kind == NEO_CALL || calls->s[k].kind == NEO_CALLM) && neo_store((const uint8_t *)calls->s[k].at + calls->s[k].len, &yes)) return 1;
    for (uint32_t j = 0; !r && j < calls->n; j++) if (calls->s[j].via == k) return 1;
    for (uint32_t j = 0; r && j < readers->n; j++) if (readers->s[j].kind < NEO_VCMP && readers->s[j].via == k) return 1;
    return 0;
}
// The order of the list, lowest first. rank = of the code around the place (0 = none), n = asked so far, dn = in the last df
// frames, mine = on the main or the flip thread. The evidence first; then every frame on those threads, every frame
// elsewhere, now and then, never. Within the first two few times a frame before often, within all the shape.
static uint32_t neo_order(uint32_t rank, uint32_t n, uint32_t dn, uint32_t df, int mine, int shape)
{
    const uint32_t r = df ? (uint32_t)((uint64_t)dn * 100u / df) : 0u, kind = !n ? 4u : r < 50u ? 3u : mine ? 1u : 2u;
    const uint32_t often = r <= 800u ? 0u : r <= 6400u ? 1u : 2u, form = shape ? (uint32_t)shape : 4u;
    return rank ? rank : kind << 28 | often << 24 | form << 20 | (r > 0xFFFFFu ? 0xFFFFFu : r);
}
// The game's executable file, for a function the system does not give by name (sceKernelDlsym searches only the library that is
// called like its module). The import tables name every function by a hash; they are in the file, not in memory.
#define NEO_HEAD 0x20000u      // so much of the tables is read: the names, the symbols and the slots of the calls come first
#define NEO_FILE 0x1000u       // so much of the file's beginning: the SELF header, the ELF header, the program headers
typedef int (*NeoRead)(uint64_t at, void *b, size_t n);   // 1 = all n bytes of the file from at on
static uint64_t neo_u64(const uint8_t *p) { uint64_t v; memcpy(&v, p, 8); return v; }
static const uint8_t *neo_ph(const uint8_t *h, uint32_t i)   // program header i, 0 = none
{
    const uint32_t elf = rs_u32(h) == 0x1D3D154Fu ? 32u + 32u * (h[24] | (uint32_t)h[25] << 8) : 0u;
    if (elf + 64u > NEO_FILE || rs_u32(h + elf) != 0x464C457Fu || i >= (h[elf + 56u] | (uint32_t)h[elf + 57u] << 8)) return 0;
    const uint64_t at = neo_u64(h + elf + 32u);
    return at < NEO_FILE && elf + at + 56u * (i + 1u) <= NEO_FILE ? h + elf + at + 56u * i : 0;
}
static uint64_t neo_file_at(const uint8_t *h, uint64_t o, uint64_t n)   // where the file has the bytes [o, o + n) of the ELF image, 0 = it has not, or they are encrypted
{
    const uint8_t *p;
    for (uint32_t i = 0; (p = neo_ph(h, i)) != 0; i++) {
        const uint32_t t = rs_u32(p);
        const uint64_t from = neo_u64(p + 8), size = neo_u64(p + 32);
        if ((t != 1u && t != 0x61000000u) || o < from || o - from > size || n > size - (o - from)) continue;
        if (rs_u32(h) != 0x1D3D154Fu) return o;
        for (uint32_t k = 0; k < (h[24] | (uint32_t)h[25] << 8); k++) {
            const uint64_t prop = neo_u64(h + 32u + 32u * k);
            if ((prop >> 20 & 0xFFFu) == i && prop & 0x800u) return prop & 0xAu ? 0u : neo_u64(h + 40u + 32u * k) + (o - from);   // 2 = encrypted, 8 = compressed
        }
    }
    return 0;
}
// *slot = the distance of the import slot of the function with this hash from the image's first byte. text = the code in
// memory: the file has to be of this very image. b has NEO_HEAD + NEO_FILE bytes. Returns 0, or why there is none.
static const char *neo_file_slot(NeoRead rd, const char *hash, const uint8_t *text, size_t len, uint8_t *b, uint64_t *slot)
{
    static const uint32_t tag[6] = { 0x61000035u, 0x61000037u, 0x61000039u, 0x6100003Fu, 0x61000029u, 0x6100002Du };   // names, symbols, slots: where, size
    uint8_t *h = b + NEO_HEAD;
    const uint8_t *p, *code = 0, *dyn = 0, *lib = 0;
    uint64_t v[6] = { 0 }, at;
    if (!rd(0, h, NEO_FILE)) return "the file cannot be read";
    for (uint32_t i = 0; (p = neo_ph(h, i)) != 0; i++) {
        const uint32_t t = rs_u32(p);
        if (t == 1u && !code) code = p;
        if (t == 2u) dyn = p;
        if (t == 0x61000000u) lib = p;
    }
    if (!code || !dyn || !lib) return "no program headers in the file";
    const uint64_t mid = len / 2u & ~(uint64_t)0xFFF, dn = neo_u64(dyn + 32), ln = neo_u64(lib + 32);
    if (!(at = neo_file_at(h, neo_u64(code + 8) + mid, 0x1000u))) return "the file is encrypted";
    if (len < 0x2000u || !rd(at, b, 0x1000u) || memcmp(b, text + mid, 0x1000u)) return "the file is of another image";
    if (dn > NEO_HEAD || !(at = neo_file_at(h, neo_u64(dyn + 8), dn)) || !rd(at, b, (size_t)dn)) return "no import tables in the file";
    for (uint64_t o = 0; o + 16u <= dn; o += 16u) for (int i = 0; i < 6; i++) if (neo_u64(b + o) == tag[i]) v[i] = neo_u64(b + o + 8u);
    const uint64_t n = ln < NEO_HEAD ? ln : NEO_HEAD;
    if (!(at = neo_file_at(h, neo_u64(lib + 8), n)) || !rd(at, b, (size_t)n)) return "no import tables in the file";
    for (int i = 0; i < 6; i += 2) if (v[i] > n || v[i + 1] > n - v[i]) return "import tables of an unknown form";
    for (uint64_t o = 1; o + 12u <= v[1]; o++) {
        const uint8_t *s = b + v[0] + o;
        if (s[-1] || s[11] != '#' || memcmp(s, hash, 11)) continue;
        for (uint64_t k = 0; k * 24u + 24u <= v[3]; k++) {
            if (rs_u32(b + v[2] + 24u * k) != o) continue;
            for (uint64_t r = 0; r + 24u <= v[5]; r += 24u) if (neo_u64(b + v[4] + r + 8u) >> 32 == k) { *slot = neo_u64(b + v[4] + r) - neo_u64(code + 16); return 0; }
        }
    }
    return "the game does not import it";
}
/* end neomap core */

// The questions. sceKernelHasNeoMode (is the hardware a Pro) is not linked, so it is asked for by name.
static const char *const k_neo_fn[NEO_ASKS] = { "sceKernelIsNeoMode", "sceKernelHasNeoMode", "sceKernelIsProspero" };
static const char *const k_neo_ask[NEO_ASKS] = { "", "has-", "ps5-" };
#define NEO_PS5 2
#define NEO_PS5_HASH "mpxAdqW7dKY"   // of its name, as import tables write it
static const char *const k_neo_clock[NEO_I_VIDEO - NEO_I_CLOCK] = { "sceKernelGetProcessTime", "sceKernelGetProcessTimeCounter", "sceKernelReadTsc",
                                                                   "sceKernelClockGettime", "sceKernelGettimeofday", "clock_gettime", "gettimeofday" };
#define NEO_LIBKERNEL 0x2001   // the handle of libkernel in every process
static const char *const k_neo_kind[9] = { "?", "call", "call", "jump", "address", "cmp", "test", "load", "other" };
#define NEO_SHOW 24            // lines of the list
static NeoMap g_neo, g_neo_v;   // the places that ask; the readers of the variables that keep the answer
static OrbisKernelModuleInfo g_neo_mi;
static GiImp g_neo_imp[NEO_IMPS];
static int g_neo_census;
static uint32_t g_neo_tries;    // looks for an import that was not there at the start
static NeoCount *g_neo_cnt;     // [the places, the readers], in memory near the image; 0 = nothing is counted
static uint32_t g_neo_was[2 * NEO_MAX], g_neo_ord[2 * NEO_MAX];   // io thread: the counts at the last list; the order
static struct { uint32_t rank; uint8_t what, bar; const char *num; } g_neo_clue[2 * NEO_MAX];   // the code around the places
static uint32_t g_neo_flip0, g_neo_want;                          // the last list's frame, frames to the next
static uint64_t g_neo_main;                                       // scePthreadSelf of the thread plugin_load runs on, 0 = fs:[0x10] is something else
static volatile uint64_t g_neo_flip;                              // of the thread that shows the frames
static volatile uint32_t g_neo_slot_n;                            // calls through the import slot
static volatile uint32_t g_neo_ps5_n, g_neo_byname;               // "is this a PS5?" answered with yes; questions looked up by name while the game runs
static int g_neo_told;                                            // the slot of that question has our answer
static int32_t neo_slot_hook(void) { __atomic_add_fetch(&g_neo_slot_n, 1u, __ATOMIC_RELAXED); return ((int32_t (*)(void))g_neo_imp[0].fn)(); }
static int32_t neo_ps5_hook(void) { __atomic_add_fetch(&g_neo_ps5_n, 1u, __ATOMIC_RELAXED); return 1; }
static int32_t neo_dlsym_hook(int32_t h, const char *name, void **p)   // census: counted, not answered
{
    for (int i = 0; name && i < NEO_ASKS; i++) if (!strcmp(name, k_neo_fn[i])) __atomic_add_fetch(&g_neo_byname, 1u, __ATOMIC_RELAXED);
    return sceKernelDlsym(h, name, p);
}
static unsigned long long neo_va(uintptr_t a) { return a - (uintptr_t)g_neo_mi.segmentInfo[0].address + 0x400000u; }   // as patch files write it
static int neo_inside(uintptr_t va, size_t len)   // of the image
{
    for (uint32_t s = 0; s < g_neo_mi.segmentCount && s < 4u; s++)
        if (g_neo_mi.segmentInfo[s].size > len && va - (uintptr_t)g_neo_mi.segmentInfo[s].address < g_neo_mi.segmentInfo[s].size - len) return 1;
    return 0;
}
static const NeoSite *neo_site(uint32_t i) { return i < g_neo.n ? &g_neo.s[i] : &g_neo_v.s[i - g_neo.n]; }   // number in g_neo_cnt
static void neo_print(void)   // the map, a few places a line. In plugin_load: STAGE only, no lg
{
    static char line[256];
    size_t l = 0;
    for (uint32_t i = 0; i < g_neo.n + g_neo_v.n; i++) {
        const NeoSite *s = neo_site(i);
        const int v = i >= g_neo.n;
        l += (size_t)snprintf(line + l, sizeof(line) - l, " %s%u:%s%s@%llx", v ? "v" : "", v ? i - g_neo.n : i, k_neo_ask[s->fn], k_neo_kind[s->kind], neo_va(s->at));
        if (s->via >= 0) l += (size_t)snprintf(line + l, sizeof(line) - l, "<%s%d%s", v && s->kind < NEO_VCMP ? "v" : "", s->via, s->yes ? "" : "~");
        if (l < 200u && i + 1u < g_neo.n + g_neo_v.n) continue;
        STAGE("NEOMAP:%s", line);
        l = 0;
    }
}
static int neo_scan(void)   // 1 = the import was found
{
    const uint8_t *text = (const uint8_t *)g_neo_mi.segmentInfo[0].address;
    size_t len = rs_readable((uintptr_t)text, g_neo_mi.segmentInfo[0].size, vcfg_va_readable);
    uint64_t t0 = sceKernelGetProcessTime();
    uint32_t stubs = 0, nvar = 0;
    uintptr_t var[8];
    if (len > 256u) gi_slots(g_neo_imp, NEO_IMPS, text, text + len, vcfg_va_readable, &stubs);
    for (int f = 0; f < NEO_ASKS; f++) if (g_neo_imp[f].slot) neo_sites(&g_neo, f, g_neo_imp[f].slot, text, text + len);
    for (uint32_t k = 0; k < g_neo.n && nvar < 8u; k++) {
        const NeoSite *s = &g_neo.s[k];
        const uint8_t *behind = (const uint8_t *)s->at + s->len;
        int yes;
        if ((s->kind != NEO_CALL && s->kind != NEO_CALLM) || behind + 64 > text + len) continue;
        uintptr_t v = neo_store(behind, &yes);
        uint32_t writers, others, was = g_neo_v.n;
        for (uint32_t i = 0; i < nvar; i++) if (var[i] == v) v = 0;
        if (!v || !(gi_prot(&g_neo_mi, v) & 2)) continue;
        var[nvar++] = v;
        if (!s->yes) yes = !yes;
        neo_readers(&g_neo_v, v, s->fn, yes, (int)k, text, text + len, &writers, &others);
        STAGE("NEOMAP: place %u keeps its answer at 0x%08llx, %d on a Pro: %u readers and callers of readers (%u dropped), %u writers, %u other uses", k,
              neo_va(v), yes, g_neo_v.n - was, g_neo_v.dropped, writers, others);
    }
    STAGE("NEOMAP: %u import slots seen, %s at 0x%llx, %s at 0x%llx, %s at 0x%llx, %u places (%u dropped), %u us", stubs, k_neo_fn[0],
          g_neo_imp[0].slot ? neo_va(g_neo_imp[0].slot) : 0ull, k_neo_fn[1], g_neo_imp[1].slot ? neo_va(g_neo_imp[1].slot) : 0ull, k_neo_fn[NEO_PS5],
          g_neo_imp[NEO_PS5].slot ? neo_va(g_neo_imp[NEO_PS5].slot) : 0ull, g_neo.n,
          g_neo.dropped, (unsigned)(sceKernelGetProcessTime() - t0));
    const int found = g_neo_imp[0].slot || g_neo_imp[1].slot || g_neo_imp[NEO_PS5].slot;
    if (found && g_neo_census) neo_print();
    return found;
}
static void neo_likely(void)   // plugin_load, before the counters change the code: the limit of the frame rate, by the code around the places
{
    const uintptr_t lo = (uintptr_t)g_neo_mi.segmentInfo[0].address, hi = lo + rs_readable(lo, g_neo_mi.segmentInfo[0].size, vcfg_va_readable);
    const uint32_t all = g_neo.n + g_neo_v.n;
    const uint64_t t0 = sceKernelGetProcessTime();
    static char line[2][256];   // to be tried, not to be tried
    size_t l[2] = { 0, 0 };
    for (uint32_t i = 0; i < all; i++) {
        const uintptr_t at = neo_site(i)->at;
        uint32_t near;
        g_neo_clue[i].what = (uint8_t)neo_clue(at, lo, hi, g_neo_imp, neo_inside, &near, &g_neo_clue[i].num);
        g_neo_clue[i].bar = g_neo_clue[i].what ? (uint8_t)(neo_bar(at, lo, hi, g_neo_imp) | (neo_for_all(&g_neo, &g_neo_v, i) ? NEO_ALL : 0)) : 0u;
        g_neo_clue[i].rank = neo_rank(g_neo_clue[i].what, near);
    }
    for (uint32_t last = 0;;) {   // by rank; places with the same one by number
        uint32_t i = all, next = ~0u;
        for (uint32_t k = 0; k < all; k++) if (g_neo_clue[k].rank > last && g_neo_clue[k].rank < next) next = g_neo_clue[k].rank;
        for (i = next == ~0u ? all : 0u; i < all; i++) {
            const int b = g_neo_clue[i].bar != 0u;
            if (g_neo_clue[i].rank != next || l[b] > 200u) continue;
            l[b] += (size_t)snprintf(line[b] + l[b], sizeof(line[b]) - l[b], " %s%u (%s%s%s%s)", i >= g_neo.n ? "v" : "", i >= g_neo.n ? i - g_neo.n : i,
                                     g_neo_clue[i].num ? g_neo_clue[i].num : "", g_neo_clue[i].num && g_neo_clue[i].what & NEO_CLOCK ? ", " : "",
                                     g_neo_clue[i].what & NEO_CLOCK ? "clock" : "", !b ? "" : g_neo_clue[i].bar & NEO_SIZE ? "; picks a picture size" : g_neo_clue[i].bar & NEO_VIDEO ? "; video output" : "; answers for others");
        }
        if (next == ~0u) break;
        last = next;
    }
    STAGE("NEOMAP: the limit of the frame rate, by the code around the places:%s%s%s | %u us", l[0] ? line[0] : " none", l[1] ? " | not to be tried:" : "",
          l[1] ? line[1] : "", (unsigned)(sceKernelGetProcessTime() - t0));
    for (uint32_t i = 0; i < all; i++) if (g_neo_clue[i].bar) g_neo_clue[i].rank = 0;
}
static uint8_t *neo_near(size_t size)   // executable memory that the whole code of the image reaches with a jump, 0 = none
{
    const uintptr_t lo = (uintptr_t)g_neo_mi.segmentInfo[0].address, hi = lo + g_neo_mi.segmentInfo[0].size;
    for (uintptr_t a = (hi + 0x2000000u) & ~(uintptr_t)0xFFFFFu; a + size < lo + 0x7E000000u; a += 0x1000000u) {
        OrbisKernelVirtualQueryInfo q;
        void *p = NULL;
        memset(&q, 0, sizeof(q));
        if (sceKernelVirtualQuery((const void *)a, 1 /* or the next piece above */, &q, sizeof(q)) == 0 && (uintptr_t)q.unk01 < a + size) continue;
        if (sceKernelMmap((void *)a, size, VM_PROT_ALL, 0x1000 | 0x2 | 0x10, -1, 0, &p) == 0 && (uintptr_t)p == a) return p;
        if (p && (uintptr_t)p != a) sceKernelMunmap(p, size);
    }
    return NULL;
}
static int neo_lie(const NeoSite *s) { return s->fn == NEO_PS5 || g_is_neo <= 0; }   // on a real Pro the answer to the other two is yes already
static void neo_count(void)   // plugin_load: a counter for every place that is still as the game has it
{
    const uint32_t all = g_neo.n + g_neo_v.n;
    const size_t head = (all * sizeof(NeoCount) + 0x3FFFu) & ~(size_t)0x3FFF;   // code and counters on pages of their own
    uint8_t *mem = all ? neo_near((head + all * NEO_THUNK + 0x3FFFu) & ~(size_t)0x3FFF) : NULL;
    uint32_t done = 0;
    for (uint32_t i = 0; mem && i < all; i++) {
        const NeoSite *s = neo_site(i);
        uint8_t b[8];
        int told = 0;
        for (uint32_t k = 0; k < g_uc_cmd.nneo && neo_lie(s); k++) told |= i == (g_uc_cmd.neo[k] & 0x7FFFu) + (g_uc_cmd.neo[k] >> 15 ? g_neo.n : 0u);
        if (!told && neo_thunk(s, g_neo_imp[s->fn].fn, &((NeoCount *)mem)[i], mem + head + i * NEO_THUNK, b)) done += (uint32_t)gi_put(s->at, b, s->len, gi_prot(&g_neo_mi, s->at));
    }
    g_neo_cnt = (NeoCount *)mem;
    STAGE("NEOMAP: %u of %u places are counted%s", done, all, mem || !all ? "" : ": no memory near the image");
}
static int g_neo_fd;
static int neo_rd(uint64_t at, void *b, size_t n) { return sceKernelLseek(g_neo_fd, (off_t)at, 0) == (off_t)at && (size_t)sceKernelRead(g_neo_fd, b, n) == n; }
// The function behind "is this a PS5?", for gi_slots. By name when the system gives it; else from the game's own slot, whose
// place the flag or the game's file tells.
static void neo_ps5_find(void)
{
    const uintptr_t base = (uintptr_t)g_neo_mi.segmentInfo[0].address;
    const char *how = "by its name", *why = 0;
    void *fn = NULL, *mem = NULL;
    uint64_t at = 0;
    if (sceKernelDlsym(NEO_LIBKERNEL, k_neo_fn[NEO_PS5], &fn) != 0) fn = NULL;
    if (!fn && g_uc_cmd.ps5at) { how = "from the flag's address"; at = g_uc_cmd.ps5at - 0x400000ull; }
    else if (!fn) {
        how = "from the game's file";
        g_neo_fd = sceKernelOpen("/app0/eboot.bin", 0, 0);
        if (g_neo_fd < 0) why = "the file does not open";
        else if (sceKernelMmap(NULL, NEO_HEAD + NEO_FILE + 0x3000u, VM_PROT_READ | VM_PROT_WRITE, 0x1000 | 0x2, -1, 0, &mem) != 0 || !mem) why = "no memory";
        else why = neo_file_slot(neo_rd, NEO_PS5_HASH, (const uint8_t *)base, rs_readable(base, g_neo_mi.segmentInfo[0].size, vcfg_va_readable), mem, &at);
        if (mem) sceKernelMunmap(mem, NEO_HEAD + NEO_FILE + 0x3000u);
        if (g_neo_fd >= 0) sceKernelClose(g_neo_fd);
    }
    if (!fn && !why) {   // a slot of the image that holds a function outside of it
        if ((at & 7u) || !neo_inside(base + at, 8)) why = "no such address in the image";
        else memcpy(&fn, (const void *)(base + at), 8);
        if (fn && (neo_inside((uintptr_t)fn, 1) || (uintptr_t)fn >> 47)) { fn = NULL; why = "the slot holds no function of the system"; }
    }
    g_neo_imp[NEO_PS5].fn = (uintptr_t)fn;
    if (!fn) { STAGE("NEOMAP: %s: not found %s: %s", k_neo_fn[NEO_PS5], how, why ? why : "the slot is empty"); return; }
    char hex[52] = "";
    for (uint32_t k = 0; k < 24u && vcfg_va_readable((uintptr_t)fn, 24); k++) snprintf(hex + 2u * k, 3, "%02x", ((const uint8_t *)fn)[k]);
    STAGE("NEOMAP: %s: found %s, slot 0x%llx, its code %s", k_neo_fn[NEO_PS5], how, at ? at + 0x400000ull : 0ull, hex);
}
static void neo_imports(void)   // the functions gi_slots looks for, but "is this a PS5?" (neo_ps5_find)
{
    void *has = NULL;
    g_neo_imp[0].fn = (uintptr_t)sceKernelIsNeoMode;
    if (sceKernelDlsym(NEO_LIBKERNEL, k_neo_fn[1], &has) == 0) g_neo_imp[1].fn = (uintptr_t)has;
    for (int i = NEO_I_CLOCK; i < NEO_I_VIDEO; i++) if (sceKernelDlsym(NEO_LIBKERNEL, k_neo_clock[i - NEO_I_CLOCK], &has) == 0) g_neo_imp[i].fn = (uintptr_t)has;
    g_neo_imp[NEO_I_VIDEO].fn = (uintptr_t)sceVideoOutOpen;
    g_neo_imp[NEO_I_VIDEO + 1].fn = (uintptr_t)sceVideoOutRegisterBuffers;
    g_neo_imp[NEO_I_DLSYM].fn = (uintptr_t)sceKernelDlsym;
}
static void neo_boot(void)   // plugin_load, after uc_boot
{
    Ps4Stat st;
    void *hk = (void *)&neo_slot_hook, *yes = (void *)&neo_ps5_hook, *byname = (void *)&neo_dlsym_hook;
    uint64_t self;
    g_neo_census = ps4_stat(LOG_DIR "/neomap", &st) == 0;
    if (!g_neo_census && !g_uc_cmd.nneo && !g_uc_cmd.ps5) return;
    if (!rs_image(&g_neo_mi)) { g_neo_census = 0; STAGE("NEOMAP: no eboot.bin among the modules, nothing done"); return; }
    __asm__ volatile(".byte " NEO_STR(NEO_SELF) : "=a"(self));   // what the counters will note
    g_neo_main = self == (uint64_t)(uintptr_t)scePthreadSelf() ? self : 0u;
    g_neo_want = 200u;
    neo_imports();
    neo_ps5_find();
    int ok = neo_scan();
    if (!ok) STAGE("NEOMAP: the game's import of the question is not there at the start%s", g_uc_cmd.nneo ? ": UNCAP neo does nothing" : ", looking again later");
    if (g_uc_cmd.ps5) {
        const uintptr_t slot = g_neo_imp[NEO_PS5].slot;
        g_neo_told = slot && gi_put(slot, &yes, 8, gi_prot(&g_neo_mi, slot));
        if (g_neo_told) g_neo_imp[NEO_PS5].fn = (uintptr_t)&neo_ps5_hook;   // for the places that are led over a counter
        STAGE("UNCAP: ps5: %s", g_neo_told ? "the game is told it runs on a PS5" : slot ? "the slot was NOT written" : "the game does not ask, or its slot was not found: nothing done");
    }
    if (ok && g_neo_census) {
        neo_likely();
        neo_count();
        if (g_neo_imp[0].slot) gi_put(g_neo_imp[0].slot, &hk, 8, gi_prot(&g_neo_mi, g_neo_imp[0].slot));
        if (g_neo_imp[NEO_I_DLSYM].slot) gi_put(g_neo_imp[NEO_I_DLSYM].slot, &byname, 8, gi_prot(&g_neo_mi, g_neo_imp[NEO_I_DLSYM].slot));
    }
    for (uint32_t i = 0; ok && i < g_uc_cmd.nneo; i++) {
        const int v = g_uc_cmd.neo[i] >> 15;
        const NeoMap *m = v ? &g_neo_v : &g_neo;
        uint32_t k = g_uc_cmd.neo[i] & 0x7FFFu;
        uint8_t b[8];
        const int lie = k >= m->n || neo_lie(&m->s[k]), ps5 = k < m->n && m->s[k].fn == NEO_PS5;
        size_t n = k < m->n && lie ? neo_answer(&m->s[k], b) : 0u;
        uintptr_t at = n ? m->s[k].at : 0u;
        STAGE("UNCAP: neo %s%u of %u: %s 0x%08llx", v ? "v" : "", k, m->n, !lie ? "this is a Pro, nothing done" : !n ? "no such place, nothing done" :
              gi_put(at, b, n, gi_prot(&g_neo_mi, at)) ? (ps5 ? "this place is told it runs on a PS5," : "this place is told it runs on a Pro,") : "NOT written,", n ? neo_va(at) : 0ull);
    }
}
static void neo_list(uint32_t flip)   // io thread: the places in the order of neo_order
{
    const uintptr_t hi = (uintptr_t)g_neo_mi.segmentInfo[0].address + g_neo_mi.segmentInfo[0].size;
    const uint32_t all = g_neo.n + g_neo_v.n, df = flip - g_neo_flip0;
    uint32_t asked = 0, often = 0;
    uintptr_t slot = 0;
    for (uint32_t i = 0; i < all; i++) {
        const NeoSite *s = neo_site(i);
        const NeoCount *c = &g_neo_cnt[i];
        const uint32_t n = c->n, dn = n - g_neo_was[i];
        const int mine = c->thr && (c->thr == g_neo_main || c->thr == g_neo_flip);
        g_neo_ord[i] = neo_order(g_neo_clue[i].rank, n, dn, df, mine, neo_shape((const uint8_t *)s->at + s->len));
        asked += n != 0u;
        often += dn && (uint64_t)dn * 2u >= df;
    }
    if (g_neo_imp[0].slot) memcpy(&slot, (const void *)g_neo_imp[0].slot, 8);
    lg("NEOMAP: frames %u..%u: %u places, %u asked so far, %u every frame | import slot: %s, %u calls through it | looked up by name: %u\n", g_neo_flip0, flip, all, asked, often,
       !slot ? "none" : slot == (uintptr_t)&neo_slot_hook ? "our counter" : slot == g_neo_imp[0].fn ? "the system's function again" : "something else", g_neo_slot_n, g_neo_byname);
    for (int row = 1; row <= NEO_SHOW; row++) {
        uint32_t i = 0;
        for (uint32_t k = 1; k < all; k++) if (g_neo_ord[k] < g_neo_ord[i]) i = k;
        if (!all || g_neo_ord[i] >> 28 >= 4u) break;   // what was never asked is listed only with evidence
        const NeoSite *s = neo_site(i);
        const NeoCount *c = &g_neo_cnt[i];
        const uint8_t *p = (const uint8_t *)s->at + s->len;
        const int v = i >= g_neo.n, shape = neo_shape(p);
        const uint32_t dn = c->n - g_neo_was[i];
        const char *num = g_neo_clue[i].num;
        char name[33] = "", via[16] = "", hex[52] = "";
        if (g_neo_main && dn && c->thr) scePthreadGetname((OrbisPthread)(uintptr_t)c->thr, name);
        name[32] = 0;
        if (s->via >= 0) snprintf(via, sizeof(via), " of %s%d%s", v && s->kind < NEO_VCMP ? "v" : "", s->via, s->yes ? "" : "~");
        for (uint32_t k = 0; k < 24u && p + 24 <= (const uint8_t *)hi; k++) snprintf(hex + 2u * k, 3, "%02x", p[k]);
        lg("NEOMAP: #%d %s%u %s%s 0x%08llx%s | %u.%02u a frame, %u in all, from frame %u, %s%s%s | %s%s%s%s | %s\n", row, v ? "v" : "", v ? i - g_neo.n : i,
           k_neo_ask[s->fn], k_neo_kind[s->kind], neo_va(s->at), via, df ? dn / df : 0u, df ? dn % df * 100u / df : 0u, c->n, c->first ? c->first - 1u : 0u,
           c->thr == g_neo_main ? "main" : c->thr == g_neo_flip ? "flip" : "thread", name[0] ? " " : "", name,
           shape == 1 ? "flag" : shape == 2 ? "branch" : shape == 3 ? "choice" : "-", num ? ", near " : "", num ? num : "", g_neo_clue[i].what & NEO_CLOCK ? ", a clock" : "", hex);
        g_neo_ord[i] = 0xFFFFFFFFu;
    }
    static char rest[256];   // the asked places the list had no room for, with their counts
    size_t l = 0;
    for (uint32_t i = 0; i <= all; i++) {
        if (i < all && g_neo_ord[i] >> 28 < 4u)
            l += (size_t)snprintf(rest + l, sizeof(rest) - l, " %s%u:%u", i >= g_neo.n ? "v" : "", i >= g_neo.n ? i - g_neo.n : i, g_neo_cnt[i].n);
        if (l < (i < all ? 200u : 1u)) continue;
        lg("NEOMAP: asked too:%s\n", rest);
        l = 0;
    }
    for (uint32_t i = 0; i < all; i++) g_neo_was[i] = g_neo_cnt[i].n;
    g_neo_flip0 = flip;
}
static void neo_flip(void) { if (g_neo_cnt) g_neo_flip = (uint64_t)(uintptr_t)scePthreadSelf(); }   // the game's thread, at a real frame
static uint64_t g_neo_t300;   // when frame g_neo_f300 was seen; 1 = the line is written
static uint32_t g_neo_f300;
static void neo_sizes(uint32_t flip, uint64_t now)   // one line at frame 600: a yes that made the game take more shows here first
{
    uint32_t w = 0, h = 0;
    size_t flex = 0, dir = 0;
    off_t at = 0;
    if (flip >= 300u && !g_neo_t300) { g_neo_t300 = now; g_neo_f300 = flip; }
    if (flip < 600u || g_neo_t300 == 1u || now <= g_neo_t300) return;
    const uint32_t draws = gv_main_target(&w, &h), rate = (uint32_t)((uint64_t)(flip - g_neo_f300) * 10000000ull / (now - g_neo_t300));
    ((int32_t (*)(size_t *))(void *)sceKernelAvailableFlexibleMemorySize)(&flex);
    ((int32_t (*)(off_t, off_t, size_t, off_t *, size_t *))(void *)sceKernelAvailableDirectMemorySize)(0, (off_t)sceKernelGetDirectMemorySize(), 0x10000, &at, &dir);
    lg("NEOMAP: at frame %u: the game's scan-out %ux%u, main target %ux%u (%u draws), %u.%u flips/s, free: %u MB direct in one piece, %u MB flexible | told PS5 %u times\n", flip,
       g_ups.own_w, g_ups.own_h, w, h, draws, rate / 10u, rate % 10u, (unsigned)(dir >> 20), (unsigned)(flex >> 20), g_neo_ps5_n);
    g_neo_t300 = 1u;
}
static void neo_io_tick(uint64_t now)   // io thread, once a second with one of the two flags
{
    static uint64_t next;
    const uint32_t flip = boot_stage_flips();
    if ((!g_neo_census && !g_neo_told) || now < next) return;
    next = now + 1000000ull;
    neo_sizes(flip, now);
    if (!g_neo_census) return;
    if (!g_neo_imp[0].slot && !g_neo_imp[1].slot && !g_neo_imp[NEO_PS5].slot && g_neo_tries < 20u) {
        g_neo_tries++;
        if (neo_scan()) lg("NEOMAP: found late, at frame %u: the game runs, so nothing is counted\n", flip);
    }
    if (!g_neo_cnt) return;
    for (uint32_t i = 0; i < g_neo.n + g_neo_v.n; i++) if (g_neo_cnt[i].n && !g_neo_cnt[i].first) g_neo_cnt[i].first = flip + 1u;
    if (flip - g_neo_flip0 < g_neo_want) return;   // after 200 frames, then after three times as many each time
    g_neo_want *= 3u;
    neo_list(flip);
}
