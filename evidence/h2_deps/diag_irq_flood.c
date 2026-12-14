/* diag_irq_flood.c - how late are 5 ms timer pulses (CLOCK_MONOTONIC, explicit pulse priority 58, thread at 58) while
 * the guest takes network interrupts? Runs SECONDS seconds and prints the worst gap between pulses and how many gaps
 * were over 7 ms. Run once with no traffic and once while the host floods the guest's forwarded ssh port with data.
 * Diagnostic only, no verdict. */
#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>
#include "../../targets/h2_deps/h2_common.h"
#define SECONDS 10
static uint64_t ns(void) { struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return (uint64_t)t.tv_sec * 1000000000ull + (uint64_t)t.tv_nsec; }
int main(void)
{
    if (h2_priority("flooddiag", 58) != 0) return 1;
    const int chid = h2_periodic(5000000L, 58);
    if (chid < 0) { perror("timer"); return 1; }
    struct _pulse p;
    uint64_t last = 0, worst = 0;
    unsigned over7 = 0, n = 0;
    while (n < SECONDS * 200) {
        if (MsgReceivePulse(chid, &p, sizeof p, NULL) == -1) continue;
        const uint64_t t = ns();
        if (last) { const uint64_t g = t - last; if (g > worst) worst = g; if (g > 7000000) ++over7; }
        last = t;
        ++n;
    }
    printf("pulses=%u worst_gap_ms=%.2f gaps_over_7ms=%u\n", n, worst / 1e6, over7);
    return 0;
}
