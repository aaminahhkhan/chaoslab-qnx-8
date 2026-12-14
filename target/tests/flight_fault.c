/* Fault fixture: wait until the actuator RUNs, freeze the robot, observe the latch.
   Prints dual-clock bracketed fault onset and the observed latch for the host verifier. */
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/mman.h>
#include <unistd.h>
#include "supervision.h"
#include "strict_parse.h"

int main(int argc, char **argv)
{
    if (argc != 4)
        return 2;
    const int fd = shm_open(argv[1], O_RDONLY, 0);
    unsigned robot_id = 0, settle_s = 0;
    if (strict_parse_u32(argv[2], &robot_id) != 0 || strict_parse_u32(argv[3], &settle_s) != 0)
        return 2;
    const pid_t robot = (pid_t)robot_id;
    if (fd == -1 || robot < 2)
        return 2;
    const simulated_actuator_t *act = mmap(NULL, sizeof *act, PROT_READ, MAP_SHARED, fd, 0);
    if (act == MAP_FAILED || act->abi != ACTUATOR_ABI)
        return 2;
    const uint64_t give_up = now_ns() + 20ULL * 1000000000ULL;
    while (atomic_load(&act->mode) != ACTUATOR_RUNNING)
        if (now_ns() > give_up) { puts("FIXTURE_ERROR never_running"); return 1; }
    sleep(settle_s);                                   /* let the ring wrap at production size */
    if (atomic_load(&act->mode) != ACTUATOR_RUNNING) {
        /* The actuator left RUNNING before any fault was injected: say what it is now and why, so the cause is on record. */
        const unsigned mode = atomic_load(&act->mode);
        if (mode == SAFE_ESTOP) {
            const actuator_stop_t early = actuator_latest_stop(act);
            printf("FIXTURE_ERROR not_running_at_fault mode=%u cause=%u stop_mono_ns=%llu now_mono_ns=%llu\n", mode, early.cause,
                   (unsigned long long)early.decision.after, (unsigned long long)now_ns());
        } else {
            printf("FIXTURE_ERROR not_running_at_fault mode=%u cause=0 stop_mono_ns=0 now_mono_ns=%llu\n", mode,
                   (unsigned long long)now_ns());
        }
        return 1;
    }
    const clock_stamp_t before = sample_clocks();
    if (kill(robot, SIGSTOP) == -1) return 1;
    const clock_stamp_t after = sample_clocks();
    printf("FAULT_CLOCK hz=%llu before=%llu,%llu,%llu after=%llu,%llu,%llu\n",
           (unsigned long long)act->cycles_per_sec,
           (unsigned long long)before.before, (unsigned long long)before.cycles,
           (unsigned long long)before.after, (unsigned long long)after.before,
           (unsigned long long)after.cycles, (unsigned long long)after.after);
    const uint64_t limit = now_ns() + 2000000000ULL;
    while (atomic_load(&act->mode) != SAFE_ESTOP)
        if (now_ns() > limit) { puts("FIXTURE_ERROR no_latch"); return 1; }
    const actuator_stop_t stop = actuator_latest_stop(act);
    printf("OBSERVED mode=SAFE_ESTOP cause=%u stop_before=%llu stop_cycles=%llu stop_after=%llu\n",
           stop.cause, (unsigned long long)stop.decision.before,
           (unsigned long long)stop.decision.cycles, (unsigned long long)stop.decision.after);
    printf("TRIALDATA hz=%llu before=%llu,%llu,%llu after=%llu,%llu,%llu stop=%llu,%llu,%llu cause=%u\n",
           (unsigned long long)act->cycles_per_sec,
           (unsigned long long)before.before, (unsigned long long)before.cycles,
           (unsigned long long)before.after, (unsigned long long)after.before,
           (unsigned long long)after.cycles, (unsigned long long)after.after,
           (unsigned long long)stop.decision.before, (unsigned long long)stop.decision.cycles,
           (unsigned long long)stop.decision.after, stop.cause);
    return 0;
}
