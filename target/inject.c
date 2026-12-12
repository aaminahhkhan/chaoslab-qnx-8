/* inject.c - breaks nav on purpose and tells motor exactly when.
 *   inject kill   <pid> [jitter_us]
 *   inject freeze <pid> [jitter_us]
 *   inject dump
 *   inject shutdown
 * Order for faults: open motor connection, wait jitter, t0 = now, apply fault, send marker(t0). */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <signal.h>
#include <pthread.h>
#include <sched.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include "chaos_proto.h"

static int send_ctl(int coid, uint32_t type)
{
    ctl_msg_t m; reply_t r;
    memset(&m, 0, sizeof m);
    m.type = type;
    if (MsgSend(coid, &m, sizeof m, &r, sizeof r) == -1) { perror("inject: MsgSend"); return -1; }
    printf("motor replied: status=%u value=%u\n", r.status, r.value);
    return (int)r.status;
}

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: inject kill|freeze <pid> [jitter_us] | dump | shutdown\n"); return 2; }

    struct sched_param sp;
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = 55;
    pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);   /* best effort */

    int coid = name_open(MOTOR_NAME, 0);
    if (coid == -1) { perror("inject: name_open (is motor running?)"); return 1; }

    if (!strcmp(argv[1], "dump"))     return send_ctl(coid, MSG_DUMP)     == 0 ? 0 : 1;
    if (!strcmp(argv[1], "shutdown")) return send_ctl(coid, MSG_SHUTDOWN) == 0 ? 0 : 1;

    uint32_t ftype = 0; int sig = 0;
    if (!strcmp(argv[1], "kill"))        { ftype = FAULT_KILL;   sig = SIGKILL; }
    else if (!strcmp(argv[1], "freeze")) { ftype = FAULT_FREEZE; sig = SIGSTOP; }
    else { fprintf(stderr, "inject: unknown fault '%s'\n", argv[1]); return 2; }
    if (argc < 3) { fprintf(stderr, "inject: need a pid\n"); return 2; }

    pid_t pid = (pid_t)atoi(argv[2]);
    unsigned jitter_us = (argc > 3) ? (unsigned)atoi(argv[3]) : 0;
    if (jitter_us) usleep(jitter_us);

    uint64_t t0 = now_ns();                 /* immediately before the fault */
    int rc = kill(pid, sig);

    marker_msg_t mk; reply_t r;
    memset(&mk, 0, sizeof mk);
    mk.type = MSG_MARKER; mk.fault_id = 1; mk.fault_type = ftype; mk.t_fault_ns = t0;
    if (MsgSend(coid, &mk, sizeof mk, &r, sizeof r) == -1) { perror("inject: marker"); return 1; }
    printf("fault %s applied to pid %d (kill() returned %d), t0=%llu\n", argv[1], (int)pid, rc, (unsigned long long)t0);
    return rc == 0 ? 0 : 1;
}
