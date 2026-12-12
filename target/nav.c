/* nav.c - pretend navigation. Sends one drive command every 10 ms.
 * This is the process ChaosLab breaks. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <pthread.h>
#include <sched.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include "chaos_proto.h"

#define NAV_PRIO   30
#define PERIOD_NS  10000000L   /* 10 ms */

int main(void)
{
    struct sched_param sp;
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = NAV_PRIO;
    if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp) != 0)
        perror("nav: setschedparam (continuing)");

    int coid;
    while ((coid = name_open(MOTOR_NAME, 0)) == -1)
        usleep(100000);                         /* wait until motor exists */

    FILE *pf = fopen("/tmp/nav.pid", "w");
    if (pf) { fprintf(pf, "%d\n", (int)getpid()); fclose(pf); }

    struct timespec next;
    clock_gettime(CLOCK_MONOTONIC, &next);
    uint32_t seq = 0;

    for (;;) {
        next.tv_nsec += PERIOD_NS;
        if (next.tv_nsec >= 1000000000L) { next.tv_sec++; next.tv_nsec -= 1000000000L; }
        clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &next, NULL);

        cmd_msg_t c;
        memset(&c, 0, sizeof c);
        c.type = MSG_CMD; c.seq = seq++; c.speed_mm_s = 500; c.t_send_ns = now_ns();
        reply_t r;
        if (MsgSend(coid, &c, sizeof c, &r, sizeof r) == -1) { perror("nav: MsgSend"); break; }
    }
    return 1;
}
