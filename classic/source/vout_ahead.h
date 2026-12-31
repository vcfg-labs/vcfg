// vout_ahead.h: the generated frame goes into the GPU's ring in front of the game's next list. On in a beta on the base PS4, LOG_DIR/vout_ahead "0" = off.
//
// For the games of vout_letgo.h that send the list of frame n + 1 and call the flip of frame n right behind it, on the same thread: our pass, sent
// in the hook of that flip, lies behind the list, the list waits for the flip (two display buffers), the flip for our pass. So the pass is sent in
// the hook of the list, before the list is handed on. Frame n is finished then (the game shows it at once), so nothing in front of the pass
// waits for anything but the GPU, the flip waits for the pass with a deadline, and the list behind waits for the flip: no circle.
//
// At the list it is not known which buffer the flip will show. With two buffers it is the one that was not shown last. That is said for every
// flip and compared, first without sending anything (shadow). A pass made for another buffer is never shown, and there is no second one in this start.
//
// Pure: compiled into main.c and, unchanged, into the host tests (tools/tests/test_vout_ahead.py). What touches the console is in vout_ahead_ps4.h.
#pragma once
#include <stdint.h>

#define VA_ROW 60u              // so many right ones in a row before the first pass goes ahead
#define VA_ROW_MOST 960u        // twice as many each time that a pass had to be dropped, up to this
#define VA_FAR_ROW 8u            // while passes go ahead the flip may come later now and then (up to 6 ms, 39 of 300 on a console), not every time: then it waits for
                                // the list, and that is the one it shows
#define VA_BEHIND_US 2000u      // "right behind the list". Where the flip waits for the GPU first it is the GPU's work of a frame
enum { VA_SHADOW, VA_GO, VA_ENDED };
enum { VA_RIGHT, VA_FAR, VA_NO_LIST, VA_MORE_LISTS, VA_NO_GUESS, VA_THREADS, VA_WRONG, VA_KINDS };

typedef struct {
    int on, only_look;          // the file; its text begins with "s": shadow only
    int st;                     // VA_SHADOW ...
    int last, before;           // the buffers of the last two flips + 1; 0 = none yet
    int guess;                  // the buffer the next flip will show, -1: cannot be said
    int flip_tid, list_tid, other_tid;   // the threads of the last flip and its list; one that sends lists and does not flip
    volatile uint32_t elsewhere;   // lists of other threads than the one that flips, since the last flip
    uint32_t lists;             // lists since the last flip
    uint64_t list_at;           // when the last one came
    uint32_t row, need;         // right ones in a row, and how many it takes; 0 = VA_ROW
    uint32_t far;               // flips far behind their list in a row
} VoAhead;

static inline uint32_t va_need(const VoAhead *s) { return s->need ? s->need : VA_ROW; }
// A list of the game, before the driver has it. 1: the first one behind a flip, on the thread that flips: a pass can go in front of it.
static inline int va_list_in(VoAhead *s, uint64_t now, int tid, int buffers)
{
    if (s->flip_tid && tid != s->flip_tid) { s->other_tid = tid; __atomic_add_fetch(&s->elsewhere, 1u, __ATOMIC_RELAXED); return 0; }
    s->list_tid = tid;
    s->list_at = now;
    if (s->lists++) return 0;
    s->guess = buffers == 2 && s->last && s->before && s->last != s->before ? s->before - 1 : -1;
    return s->guess >= 0;
}
// A flip of the game. What was said about it at the list?
static inline int va_flip_in(VoAhead *s, uint64_t now, int tid, int index)
{
    const uint32_t other = __atomic_exchange_n(&s->elsewhere, 0u, __ATOMIC_RELAXED), n = s->lists;
    const int first = !s->flip_tid;
    int r = VA_RIGHT;
    if ((other && !first) || (n && tid != s->list_tid)) r = VA_THREADS;
    else if (!n) r = VA_NO_LIST;
    else if (s->guess < 0) r = VA_NO_GUESS;
    else if (s->guess != index) r = VA_WRONG;
    else if (n > 1u) r = VA_MORE_LISTS;
    else if (now - s->list_at > VA_BEHIND_US) r = VA_FAR;
    s->flip_tid = tid;
    s->before = s->last; s->last = index + 1;
    s->lists = 0u; s->guess = -1;
    s->row = r == VA_RIGHT ? s->row + 1u : 0u;
    s->far = r == VA_FAR ? s->far + 1u : 0u;
    return r;
}
// The flip came for which a pass had been sent (sent) or not. 1: the pass may be shown. A flip that comes late behind the one list is the right one too.
static inline int va_judge(VoAhead *s, int r, int sent)
{
    if (s->st != VA_GO || r == VA_RIGHT || (sent && r == VA_FAR && s->far < VA_FAR_ROW)) return sent;
    s->st = VA_SHADOW;
    s->row = 0u;
    if (!sent) return 0;
    if (r == VA_WRONG || r == VA_THREADS) s->st = VA_ENDED;
    else if ((s->need = 2u * va_need(s)) > VA_ROW_MOST) s->need = VA_ROW_MOST;
    return 0;
}
static inline const char *va_kind(int r)
{
    static const char *const n[VA_KINDS] = { "right", "far behind its list", "without a list", "behind more than one list", "nothing said", "list and flip on two threads", "another buffer" };
    return r >= 0 && r < VA_KINDS ? n[r] : "?";
}

// Two halves of one flip hook with the game in between. The hook runs on a stack of its own; at the place where the game's flip must have come it goes
// back to whoever called it, and the hook of the real flip takes it up again there. from: where the stack pointer of this side is kept.
#define VA_ABI __attribute__((sysv_abi))   // the console's own; for the test on a PC
static __attribute__((naked, noinline)) void VA_ABI va_switch(uintptr_t *from, uintptr_t to)
{
    __asm__("pushq %rbp\n\tpushq %rbx\n\tpushq %r12\n\tpushq %r13\n\tpushq %r14\n\tpushq %r15\n\t"
            "movq %rsp, (%rdi)\n\tmovq %rsi, %rsp\n\t"
            "popq %r15\n\tpopq %r14\n\tpopq %r13\n\tpopq %r12\n\tpopq %rbx\n\tpopq %rbp\n\tretq");
}
// The first switch to it begins fn, which never returns. top: a multiple of 16
static inline uintptr_t va_begin(void *top, void (VA_ABI *fn)(void))
{
    uint64_t *p = (uint64_t *)top - 8;
    for (int i = 0; i < 8; i++) p[i] = 0u;
    p[6] = (uint64_t)(uintptr_t)fn;
    return (uintptr_t)p;
}
