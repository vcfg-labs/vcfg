// start_wanted.h - this start ends because the player wants a new one (menu_restart.h). Part of main.c, io thread.
//
// What a start puts on the disk in case it dies, the next one reads as "it died", and something is off for the rest of the version. An end
// that the player has asked for says nothing of that kind, so all of it is taken back here, in one place. A new mark of that sort belongs here.
//   rmode-, uncap-<TITLE>.txt            a change of the game on trial (render_mode.h, uncap_auto.h)
//   pro_try-, pro_cls-<TITLE>.strike     a PS4 Pro start before its 600 / 180 good frames
//   late60-, camvec-<TITLE>.strike       before 600 good frames
//   betaexp-<TITLE>.ini                  the run marker: two ends in a row before frame 720, or no flip for 10 s
//   classic-<TITLE>.auto                 a start that tries the canvas once more has a longer pause in it already
//   pad-<TITLE>.txt                      the pad hook, before the game has read its pad for 5 s
//   search-<TITLE>.lost                  "armed:" while the search for vectors runs (search_mark.h); its verdict stays
//   hz_try                               an output rate that the console has not outlived yet
// Not here: safe-<TITLE>.boot and dm_less-<TITLE>.try are gone at frame 120, before there is a menu; memstrike-, adapt-, early- and hz_died- are about
// crashes only; .nopool, .lost, .low, .refused and .miss say what a start has seen, however it ends.
// "taken" in flex120-<TITLE> (x3_least.h) stays as well: it is gone seconds after the start, or something is wrong with that start.
// on = 0: the system has refused. The start goes on, and what still guards it is put back.
static void start_wanted(int on)
{
    static int pro, late, cam, beta, pad;
    static char memo[sizeof(g_memo_line)];
    rm_wanted(on);
    cr_wanted(on);   // canvas_reserve.h
    search_wanted(on);
    if (on) {
        ua_restarts();   // these two are not put back: frames were shown, and the rate is asked for again with a mark of its own
        hz_try_clear();
#ifdef PRODIAG_ENABLED
        pro = __atomic_exchange_n(&g_pro_try_strike_armed, 0, __ATOMIC_ACQ_REL);
        if (pro) pro_try_strike_clear();
#endif
        late = __atomic_exchange_n(&g_late60_strike_armed, 0, __ATOMIC_ACQ_REL);
        if (late) late60_strike_clear();
        cam = __atomic_exchange_n(&g_camvec_strike_armed, 0, __ATOMIC_ACQ_REL);
        if (cam && g_camvec_leftover) vstrike_write("camvec", g_camvec_leftover);   // as this start has found it
        else if (cam) vstrike_clear("camvec");
        beta = g_bx_armed && g_bx.run;
        if (beta) { g_bx.run = 0; beta_exp_write(); }
        memo[0] = 0;
        if (g_memo_retry && g_memo_busy_try >= 0 && !g_ladder_wrote_memo) {   // no answer yet: the next start asks again
            memcpy(memo, g_memo_line, sizeof(memo));
            if (g_memo_retry == 1) classic_memo_mark('0');
            else classic_memo_wait_put(0u, gbm_num(g_memo_line, " next=", 0u) / 2u);
        }
        pad = g_pad_tries;
        if (pad > 0) { g_pad_tries = -1; pad_note(pad - 1); }
        STAGE("MENU RESTART: taken back: Pro %d late60 %d camvec %d beta %d memo %d pad %d", pro, late, cam, beta, memo[0] != 0, pad > 0);
        return;
    }
#ifdef PRODIAG_ENABLED
    if (pro && !g_pro_wd.armed_cleared && !__atomic_load_n(&g_pro_try_tripped, __ATOMIC_ACQUIRE) && pro_try_strike_write("armed: the start goes on, a restart was refused"))
        __atomic_store_n(&g_pro_try_strike_armed, 1, __ATOMIC_RELEASE);
#endif
    if (late && late60_strike_write()) __atomic_store_n(&g_late60_strike_armed, 1, __ATOMIC_RELEASE);
    if (cam && vstrike_write("camvec", g_camvec_leftover + 1)) __atomic_store_n(&g_camvec_strike_armed, 1, __ATOMIC_RELEASE);
    if (beta) { g_bx.run = 1; beta_exp_write(); }
    if (memo[0] && g_memo_retry) { memcpy(g_memo_line, memo, sizeof(memo)); classic_memo_put(); }
    if (pad > 0) { pad_note(pad); g_pad_tries = pad; }
}
