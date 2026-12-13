/* inject.c - breaks nav on purpose and tells motor exactly when.
 *   inject kill   <pid> [jitter_us [deadline_ns]]
 *   inject freeze <pid> [jitter_us [deadline_ns]]
 *   inject dump
 *   inject shutdown
 * With a deadline, jitter is added to the absolute monotonic deadline.
 * Order: open motor connection, wait, t0 = now, apply fault, send marker(t0). */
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
#include "trial_deadline.h"
#include "dual_clock.h"

static int send_ctl(int coid, uint32_t type)
{
    ctl_msg_t m; reply_t r;
    memset(&m, 0, sizeof m);
    m.type = type;
    if (send_with_timeout(coid, &m, sizeof m, &r, sizeof r, CONTROL_IPC_BUDGET_NS) == -1) { perror("inject: MsgSend"); return -1; }
    printf("motor replied: status=%u value=%u\n", r.status, r.value);
    return (int)r.status;
}

int main(int argc, char **argv)
{
    if (argc < 2) { fprintf(stderr, "usage: inject kill|freeze <pid> [jitter_us [deadline_ns]] | dump | shutdown\n"); return 2; }

    if (configure_fifo("inject", 55) != 0)
        return 1;

    int coid = name_open(MOTOR_NAME, 0);
    if (coid == -1) { perror("inject: name_open (is motor running?)"); return 1; }

    if (!strcmp(argv[1], "dump"))     return send_ctl(coid, MSG_DUMP)     == 0 ? 0 : 1;
    if (!strcmp(argv[1], "shutdown")) return send_ctl(coid, MSG_SHUTDOWN) == 0 ? 0 : 1;

    uint32_t ftype = 0; int sig = 0;
    if (!strcmp(argv[1], "kill"))        { ftype = FAULT_KILL;   sig = SIGKILL; }
    else if (!strcmp(argv[1], "freeze")) { ftype = FAULT_FREEZE; sig = SIGSTOP; }
    else { fprintf(stderr, "inject: unknown fault '%s'\n", argv[1]); return 2; }
    if (argc < 3) { fprintf(stderr, "inject: need a pid\n"); return 2; }

    /* kill(0, ...) signals the caller's whole process group and kill(-1, ...) every process it may signal, so the pid
     * must be a plain decimal number above 1; the jitter must be a plain decimal number too. */
    char *end = NULL;
    errno = 0;
    const long pid_value = strtol(argv[2], &end, 10);
    if (argv[2][0] < '0' || argv[2][0] > '9' || *end || errno || pid_value <= 1 || pid_value > INT32_MAX) {
        fprintf(stderr, "inject: bad pid '%s'\n", argv[2]);
        return 2;
    }
    pid_t pid = (pid_t)pid_value;
    unsigned jitter_us = 0;
    if (argc > 3) {
        errno = 0;
        const unsigned long jitter_value = strtoul(argv[3], &end, 10);
        if (argv[3][0] < '0' || argv[3][0] > '9' || *end || errno || jitter_value > UINT32_MAX) {
            fprintf(stderr, "inject: bad jitter '%s'\n", argv[3]);
            return 2;
        }
        jitter_us = (unsigned)jitter_value;
    }
    int wait_rc = 0;
    if (argc > 4)
        wait_rc = wait_for_trial_deadline(argv[4], (uint64_t)jitter_us * 1000);
    else if (jitter_us)
        wait_rc = wait_until_trial_time(now_ns() + (uint64_t)jitter_us * 1000);
    if (wait_rc != 0) {
        fprintf(stderr, "inject: fault deadline error %d\n", wait_rc);
        return 1;
    }

    clock_stamp_t before = sample_clocks();
    int rc = kill(pid, sig);
    clock_stamp_t after = sample_clocks();
    uint64_t t0 = before.before;

    marker_msg_t mk; reply_t r;
    memset(&mk, 0, sizeof mk);
    mk.type = MSG_MARKER; mk.fault_id = 1; mk.fault_type = ftype; mk.t_fault_ns = t0;
    if (send_with_timeout(coid, &mk, sizeof mk, &r, sizeof r, COMMAND_IPC_BUDGET_NS) == -1) { perror("inject: marker"); return 1; }
    printf("FAULT_CLOCK hz=%llu before=%llu,%llu,%llu after=%llu,%llu,%llu\n",
           (unsigned long long)cycle_frequency(),
           (unsigned long long)before.before, (unsigned long long)before.cycles,
           (unsigned long long)before.after, (unsigned long long)after.before,
           (unsigned long long)after.cycles, (unsigned long long)after.after);
    printf("fault %s applied to pid %d (kill() returned %d), t0=%llu\n", argv[1], (int)pid, rc, (unsigned long long)t0);
    return rc == 0 ? 0 : 1;
}
