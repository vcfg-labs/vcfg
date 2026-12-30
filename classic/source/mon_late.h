// The cadence monitor with events (monev) on a console whose cores the game keeps busy.
//
// The monitor is created with the default priority. A game that puts more work with a better priority on every core lets it run late: seen on
// a PS4 Pro on 2026-12-25 in CUSA11560 whenever the player turns on Eagle Vision, 0.2 ms behind the vblank before, 5 to 7 ms during it, a third of
// the refreshes and of our frames not seen at all. What the screen showed was not measured; the monitor lost the times the pacer gets.
// Core 6 is no way out with events (see mon_thread), a better priority is: the monitor works about 4 ms in a second.
// Asked for once, after a whole window that was late, and taken back when the next window is not at least twice as good.
// Only windows in play (FG on) count: a menu or a load can be late by itself and would spend the one request before the game is played.
// A start where generated frames never reach the screen (FG off, 60 fps title, inert) is therefore never judged: the monitor paces nothing there.
// A monitor already at the best priority has nothing to ask for: that is said once and SetPrio is not called.
/* mon late core */
#define MON_LATE_WIN_US 2000000ull
#define MON_LATE_MIN_N  40u      // vblanks seen in a window; fewer say nothing (a load, a rest)
#define MON_LATE_US     2000u    // average behind the vblank; a healthy monitor has 0.2 to 0.4 ms
#define MON_LATE_PRIO   256      // the best one a title may ask for
enum { MON_LATE_WATCH = 0, MON_LATE_RAISED, MON_LATE_DONE };
enum { MON_LATE_NOTHING = 0, MON_LATE_RAISE, MON_LATE_KEEP, MON_LATE_BACK };
typedef struct {
    int state;
    uint32_t n, before_us, after_us;
    uint64_t t0, sum;
} MonLate;
// One vblank seen lat_us late at now_us. Says what to do with the priority.
static int mon_late_step(MonLate *m, uint64_t now_us, uint64_t lat_us, int in_play)
{
    if (m->state == MON_LATE_DONE) return MON_LATE_NOTHING;
    if (!in_play) {   // not counted, and a fresh window once play is back
        m->t0 = 0u;
        return MON_LATE_NOTHING;
    }
    if (!m->t0 || now_us < m->t0 || now_us - m->t0 > 2u * MON_LATE_WIN_US) {   // first one, or nothing seen for long: a new window
        m->t0 = now_us;
        m->n = 0u;
        m->sum = 0u;
        return MON_LATE_NOTHING;
    }
    m->n++;
    m->sum += lat_us;
    if (now_us - m->t0 < MON_LATE_WIN_US) return MON_LATE_NOTHING;
    const uint32_t n = m->n, avg = (uint32_t)(m->sum / m->n);
    m->t0 = now_us;
    m->n = 0u;
    m->sum = 0u;
    if (n < MON_LATE_MIN_N) return MON_LATE_NOTHING;
    if (m->state == MON_LATE_WATCH) {
        if (avg < MON_LATE_US) return MON_LATE_NOTHING;
        m->before_us = avg;
        m->state = MON_LATE_RAISED;
        return MON_LATE_RAISE;
    }
    m->after_us = avg;
    m->state = MON_LATE_DONE;
    return avg * 2u <= m->before_us ? MON_LATE_KEEP : MON_LATE_BACK;
}
/* end mon late core */

static void mon_late_look(uint64_t vb_t, int in_play)
{
    static MonLate m;
    static int32_t old_prio;
    const uint64_t now = sceKernelGetProcessTime();
    const int act = mon_late_step(&m, now, now > vb_t ? now - vb_t : 0u, in_play);
    if (act == MON_LATE_RAISE) {
        int32_t rg = scePthreadGetprio(scePthreadSelf(), &old_prio);
        if (rg == 0 && old_prio <= MON_LATE_PRIO) {   // lower is better
            lg("cadence monitor: %u us behind the vblank in play, priority already %d - nothing to raise\n", m.before_us, (int)old_prio);
            m.state = MON_LATE_DONE;
            return;
        }
        int32_t rs = rg == 0 ? scePthreadSetprio(scePthreadSelf(), MON_LATE_PRIO) : rg;
        lg("cadence monitor: %u us behind the vblank -> priority %d to %d: 0x%08x\n", m.before_us, (int)old_prio, MON_LATE_PRIO, (unsigned)rs);
        if (rs != 0) m.state = MON_LATE_DONE;
    } else if (act == MON_LATE_KEEP) {
        lg("cadence monitor: priority kept, %u -> %u us behind the vblank\n", m.before_us, m.after_us);
    } else if (act == MON_LATE_BACK) {
        int32_t rs = scePthreadSetprio(scePthreadSelf(), old_prio);
        lg("cadence monitor: priority back to %d, it did not help: %u -> %u us behind the vblank: 0x%08x\n", (int)old_prio, m.before_us, m.after_us,
           (unsigned)rs);
    }
}
