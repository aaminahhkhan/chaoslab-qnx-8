/* chaoslab_inject.c - generic fault injector for any process a rules file started.
 *   chaoslab_inject SIGNAME <pid> [jitter_us [deadline_ns]]
 *   chaoslab_inject now
 * Waits (pulse-driven) for the optional deadline plus jitter, brackets the signal with two dual-clock samples
 * (CLOCK_MONOTONIC and ClockCycles), sends the signal, and prints one FAULT_CLOCK record and one t0 line.
 * It speaks no protocol with the target: the target never needs to know ChaosLab exists. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <signal.h>
#include <unistd.h>
#include "realtime.h"
#include "strict_parse.h"
#include "trial_deadline.h"
#include "dual_clock.h"

static const struct { const char *name; int number; } SIGNALS[] = {
    {"SIGKILL", SIGKILL}, {"SIGSTOP", SIGSTOP}, {"SIGTERM", SIGTERM}, {"SIGINT", SIGINT},
    {"SIGHUP", SIGHUP}, {"SIGUSR1", SIGUSR1}, {"SIGUSR2", SIGUSR2},
};

int main(int argc, char **argv)
{
    if (argc == 2 && !strcmp(argv[1], "now")) {
        printf("t_ns=%llu\n", (unsigned long long)now_ns());
        return 0;
    }
    if (argc < 3 || argc > 5) {
        fprintf(stderr, "usage: chaoslab_inject SIGNAME <pid> [jitter_us [deadline_ns]] | now\n");
        return 2;
    }
    int sig = 0;
    for (unsigned i = 0; i < sizeof SIGNALS / sizeof SIGNALS[0]; i++)
        if (!strcmp(argv[1], SIGNALS[i].name)) sig = SIGNALS[i].number;
    char *end = NULL;
    long pid = strtol(argv[2], &end, 10);
    if (!sig || *end || pid <= 1) { fprintf(stderr, "chaoslab_inject: bad signal or pid\n"); return 2; }
    unsigned jitter_us = 0;
    if (argc > 3 && strict_parse_u32(argv[3], &jitter_us) != 0) {
        fprintf(stderr, "chaoslab_inject: bad jitter_us (plain non-negative number required)\n");
        return 2;
    }
    if (configure_fifo("chaoslab_inject", 55) != 0)
        return 1;
    int wait_rc = 0;
    if (argc > 4)
        wait_rc = wait_for_trial_deadline(argv[4], (uint64_t)jitter_us * 1000);
    else if (jitter_us)
        wait_rc = wait_until_trial_time(now_ns() + (uint64_t)jitter_us * 1000);
    if (wait_rc != 0) { fprintf(stderr, "chaoslab_inject: fault deadline error %d\n", wait_rc); return 1; }

    clock_stamp_t before = sample_clocks();
    int rc = kill((pid_t)pid, sig);
    clock_stamp_t after = sample_clocks();
    printf("FAULT_CLOCK hz=%llu before=%llu,%llu,%llu after=%llu,%llu,%llu\n",
           (unsigned long long)cycle_frequency(),
           (unsigned long long)before.before, (unsigned long long)before.cycles,
           (unsigned long long)before.after, (unsigned long long)after.before,
           (unsigned long long)after.cycles, (unsigned long long)after.after);
    printf("fault %s applied to pid %d (kill() returned %d), t0=%llu\n", argv[1], (int)pid, rc,
           (unsigned long long)before.before);
    return rc == 0 ? 0 : 1;
}
