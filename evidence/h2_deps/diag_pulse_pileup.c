/* diag_pulse_pileup.c - do periodic timer pulses pile up while the receiver is busy, or merge into one?
 * A 5 ms timer (CLOCK_MONOTONIC, explicit pulse priority 58) delivers pulses to a thread that, after a few normal
 * receives, stays away for BUSY_MS. Then it counts the pulses waiting (non-blocking receives) and reads the timer's
 * overrun count. Repeated ROUNDS times. Diagnostic only, no verdict. */
#include <stdio.h>
#include <errno.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>
#include "../../targets/h2_deps/h2_common.h"
#define BUSY_MS 50
#define ROUNDS 5
int main(void)
{
    if (h2_priority("diag", 58) != 0) return 1;
    const int chid = ChannelCreate(_NTO_CHF_PRIVATE);
    const int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, 58, _PULSE_CODE_MINAVAIL, 0);
    timer_t t;
    struct itimerspec it = { { 0, 5000000 }, { 0, 5000000 } };
    if (chid < 0 || coid < 0 || timer_create(CLOCK_MONOTONIC, &ev, &t) == -1 || timer_settime(t, 0, &it, NULL) == -1) { perror("setup"); return 1; }
    struct _pulse p;
    for (int r = 0; r < ROUNDS; ++r) {
        for (int i = 0; i < 4; ++i) MsgReceivePulse(chid, &p, sizeof p, NULL);
        struct timespec busy = { 0, BUSY_MS * 1000000L };
        nanosleep(&busy, NULL);
        int waiting = 0;
        for (;;) {   /* drain without blocking */
            uint64_t zero = 0;
            TimerTimeout(CLOCK_MONOTONIC, _NTO_TIMEOUT_RECEIVE, NULL, &zero, NULL);
            if (MsgReceivePulse(chid, &p, sizeof p, NULL) == -1) break;
            ++waiting;
        }
        printf("round=%d busy_ms=%d pulses_expected=%d pulses_waiting=%d timer_overruns=%d\n", r, BUSY_MS, BUSY_MS / 5,
               waiting, timer_getoverrun(t));
    }
    return 0;
}
