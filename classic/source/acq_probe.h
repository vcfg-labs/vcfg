#pragma once
// acq_probe (LOG_DIR/acq_probe, off without the file in every build): which async compute queues the game maps and how often it rings them. A
// diagnostic: it changes nothing, and it answers whether a later version could run frame generation on a compute pipe of its own.
//  * sceGnmMapComputeQueue and sceGnmDingDong are hooked only when the flag is on, before the game's first submit, and stay until plugin_unload.
//  * sceGnmMapComputeQueueWithPriority and sceGnmDingDongForWorkload are not hooked: an import that an old firmware does not have is a risk
//    for every title. A ring on a queue that sceGnmMapComputeQueue never returned is counted on its own, so the log shows when they matter.
//  * One line for flips 600..1200, one more whenever the game maps a queue on another pipe later.
/* acq probe core (pure: tools/tests/test_acq_probe.py) */
#define ACQP_PIPES 7u       // the pipes the driver gives to a game
#define ACQP_VQ 64u         // queue ids counted one by one
#define ACQP_FROM 600u      // the window starts here: past the boot
#define ACQP_FLIPS 600u     // and is this long
typedef struct {
    volatile uint32_t pipes;       // pipes with a mapped queue
    volatile uint32_t maps, refused, rings, strange;   // strange: rings on a queue not seen being mapped
    volatile uint64_t known, rung; // bit = queue id
} AcqP;
typedef struct { uint32_t flip0, rings0, pipes_said; int phase; } AcqpWin;   // phase: 0 before the window, 1 in it, 2 reported

static void acqp_map(AcqP *a, uint32_t pipe, int32_t vq)
{
    if (vq <= 0) { __atomic_add_fetch(&a->refused, 1u, __ATOMIC_RELAXED); return; }
    __atomic_add_fetch(&a->maps, 1u, __ATOMIC_RELAXED);
    if ((uint32_t)vq < ACQP_VQ) __atomic_or_fetch(&a->known, 1ull << vq, __ATOMIC_RELAXED);
    if (pipe < 32u) __atomic_or_fetch(&a->pipes, 1u << pipe, __ATOMIC_RELAXED);
}
static void acqp_ring(AcqP *a, uint32_t vq)
{
    __atomic_add_fetch(&a->rings, 1u, __ATOMIC_RELAXED);
    if (vq < ACQP_VQ) __atomic_or_fetch(&a->rung, 1ull << vq, __ATOMIC_RELAXED);
    if (vq >= ACQP_VQ || !((__atomic_load_n(&a->known, __ATOMIC_RELAXED) >> vq) & 1u)) __atomic_add_fetch(&a->strange, 1u, __ATOMIC_RELAXED);
}
// the lowest pipe without a queue of the game, -1 = none
static int acqp_free_pipe(uint32_t pipes)
{
    for (uint32_t p = 0; p < ACQP_PIPES; p++) if (!((pipes >> p) & 1u)) return (int)p;
    return -1;
}
// 1 = write the line now; *x10 = rings per flip in the window, times 10
static int acqp_due(AcqpWin *w, const AcqP *a, uint32_t flips, uint32_t *x10)
{
    const uint32_t rings = __atomic_load_n(&a->rings, __ATOMIC_RELAXED), pipes = __atomic_load_n(&a->pipes, __ATOMIC_RELAXED);
    if (w->phase == 0) {
        if (flips >= ACQP_FROM) { w->phase = 1; w->flip0 = flips; w->rings0 = rings; }
        return 0;
    }
    const uint32_t n = flips - w->flip0;
    if (n < ACQP_FLIPS || (w->phase == 2 && pipes == w->pipes_said)) return 0;
    *x10 = (uint32_t)(((uint64_t)(rings - w->rings0) * 10u + n / 2u) / n);
    w->phase = 2; w->pipes_said = pipes; w->flip0 = flips; w->rings0 = rings;
    return 1;
}
/* end acq probe core */

#ifndef ACQP_HOST_TEST
int32_t sceGnmMapComputeQueue(uint32_t pipe, uint32_t queue, void *ring, uint32_t ring_dw, void *readptr);
int64_t sceGnmDingDong(uint32_t vqid, uint32_t next_dw);
HOOK_INIT(sceGnmMapComputeQueue);
HOOK_INIT(sceGnmDingDong);
static AcqP g_acqp;
static int g_acqp_hooked;

int32_t sceGnmMapComputeQueue_hook(uint32_t pipe, uint32_t queue, void *ring, uint32_t ring_dw, void *readptr)
{
    const int32_t vq = HOOK_CONTINUE(sceGnmMapComputeQueue, int32_t (*)(uint32_t, uint32_t, void *, uint32_t, void *), pipe, queue, ring, ring_dw,
                                     readptr);
    acqp_map(&g_acqp, pipe, vq);
    return vq;
}
int64_t sceGnmDingDong_hook(uint32_t vqid, uint32_t next_dw)
{
    acqp_ring(&g_acqp, vqid);
    return HOOK_CONTINUE(sceGnmDingDong, int64_t (*)(uint32_t, uint32_t), vqid, next_dw);
}
static void acqp_install(void)   // plugin_load
{
    if (!mem_on(MEM_ACQ_PROBE)) return;
    mem_arm(MEM_ACQ_PROBE);   // a start that dies before the first line switches the probe off for this title
    HOOK32(sceGnmMapComputeQueue);
    HOOK32(sceGnmDingDong);
    g_acqp_hooked = 1;
    STAGE("acq_probe: hooks map=%d ring=%d, the count runs from flip %u for %u flips", Detour_sceGnmMapComputeQueue.StubPtr != NULL,
          Detour_sceGnmDingDong.StubPtr != NULL, ACQP_FROM, ACQP_FLIPS);
}
static void acqp_remove(void)   // plugin_unload
{
    if (!g_acqp_hooked) return;
    g_acqp_hooked = 0;
    if (Detour_sceGnmMapComputeQueue.StubPtr) UNHOOK(sceGnmMapComputeQueue);
    if (Detour_sceGnmDingDong.StubPtr) UNHOOK(sceGnmDingDong);
}
static void acqp_io_tick(void)   // IO thread
{
    static AcqpWin w;
    uint32_t x10 = 0;
    if (!g_acqp_hooked || !acqp_due(&w, &g_acqp, g_flips + g_vo_submit_flips, &x10)) return;
    mem_disarm(MEM_ACQ_PROBE);
    STAGE("acq_probe: game compute queues: pipe_mask=0x%02x queues=%u refused=%u rung=0x%llx dingdong/flip=%u.%u unseen=%u; free pipe=%d",
          g_acqp.pipes, g_acqp.maps, g_acqp.refused, (unsigned long long)g_acqp.rung, x10 / 10u, x10 % 10u, g_acqp.strange,
          acqp_free_pipe(g_acqp.pipes));
}
#endif
