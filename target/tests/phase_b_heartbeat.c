/* Pulse-driven 1 ms observer. Buffer samples so SSH cannot change the cadence. */
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>
#include "realtime.h"

enum { SLOT_NS = 1000000, SLOTS = 3500, OBSERVER_PRIORITY = 40 };
static struct { uint64_t deadline, actual; } samples[SLOTS];

static int wait_slot(deadline_pulse_t *pulse, uint64_t deadline)
{
    struct _itimer arm = { .nsec = deadline };
    if (TimerSettime(pulse->timer, TIMER_ABSTIME, &arm, NULL) == -1)
        return -1;
    uint64_t limit = deadline + 250000000;
    if (TimerTimeout(CLOCK_MONOTONIC, TIMER_ABSTIME | _NTO_TIMEOUT_RECEIVE, NULL, &limit, NULL) == -1)
        return -1;
    struct _pulse received;
    return MsgReceivePulse(pulse->channel, &received, sizeof received, NULL) == 0 &&
           received.code == DEADLINE_PULSE_CODE ? 0 : -1;
}

static int pause_sampled_process(pid_t target)
{
    if (configure_fifo("heartbeat-control", OBSERVER_PRIORITY + 1) != 0)
        return 1;
    deadline_pulse_t pulse;
    if (deadline_pulse_open(&pulse) != 0 || wait_slot(&pulse, now_ns() + 1000000000) == -1)
        return 1;
    uint64_t before = now_ns();
    if (kill(target, SIGSTOP) == -1)
        return 1;
    int waited = wait_slot(&pulse, now_ns() + 25000000);
    int resumed = kill(target, SIGCONT);
    printf("OWN_PROCESS_PAUSE before_ns=%llu after_ns=%llu\n",
           (unsigned long long)before, (unsigned long long)now_ns());
    fflush(stdout);
    deadline_pulse_close(&pulse);
    return waited || resumed ? 1 : 0;
}

int main(int argc, char **argv)
{
    if (argc != 2 || (strcmp(argv[1], "baseline") && strcmp(argv[1], "process-pause")))
        return 2;
    if (configure_fifo("heartbeat", OBSERVER_PRIORITY) != 0)
        return 1;
    pid_t child = 0;
    if (!strcmp(argv[1], "process-pause")) {
        pid_t self = getpid();
        child = fork();
        if (child == -1)
            return 1;
        if (!child)
            _Exit(pause_sampled_process(self));
    }
    deadline_pulse_t pulse;
    if (deadline_pulse_open(&pulse) != 0)
        return 1;
    const struct _itimer tolerance = { .nsec = 1 };
    if (TimerSettime(pulse.timer, TIMER_TOLERANCE, &tolerance, NULL) == -1)
        return 1;
    puts("READY");
    fflush(stdout);
    uint64_t slot = now_ns() + SLOT_NS;
    const uint64_t end = slot + SLOTS * (uint64_t)SLOT_NS;
    unsigned count = 0;
    while (slot < end && count < SLOTS) {
        if (wait_slot(&pulse, slot) == -1) {
            perror("heartbeat pulse");
            return 1;
        }
        uint64_t actual = now_ns();
        if (actual < slot)
            return 1;
        samples[count].deadline = slot;
        samples[count++].actual = actual;
        slot += ((actual - slot) / SLOT_NS + 1) * SLOT_NS;
    }
    if (child) {
        int status;
        if (waitpid(child, &status, 0) != child || !WIFEXITED(status) || WEXITSTATUS(status))
            return 1;
    }
    puts("deadline_ns,sample_ns");
    for (unsigned i = 0; i < count; ++i)
        printf("%llu,%llu\n", (unsigned long long)samples[i].deadline,
               (unsigned long long)samples[i].actual);
    deadline_pulse_close(&pulse);
    return fflush(stdout) != 0;
}
