/* D1 guest clock reference with verified CPU placement before and after each wait. */
#include <stdint.h>
#include <stdio.h>
#include "dual_clock.h"
#include "realtime.h"

enum { SAMPLES_PER_PAIR = 10 };

static int pin_to(unsigned cpu)
{
    if (ThreadCtl(_NTO_TCTL_RUNMASK, (void *)(uintptr_t)(1u << cpu)) == -1)
        return -1;
    if (SchedGetCpuNum() != cpu) {
        errno = EINVAL;
        return -1;
    }
    return 0;
}

int main(void)
{
    if (configure_fifo("d1-cross-cpu", 48) != 0)
        return 1;
    const uint64_t hz = cycle_frequency();
    if (!hz)
        return 1;
    deadline_pulse_t pulse;
    if (deadline_pulse_open(&pulse) != 0)
        return 1;
    const struct _itimer tolerance = { .nsec = 1 };
    if (TimerSettime(pulse.timer, TIMER_TOLERANCE, &tolerance, NULL) == -1)
        return 1;
    puts("source_cpu,target_cpu,actual_source_cpu,actual_target_cpu,start_before_ns,start_cycles,start_after_ns,end_before_ns,end_cycles,end_after_ns,cycles_per_sec");
    for (unsigned source = 0; source < 2; ++source) {
        for (unsigned target = 0; target < 2; ++target) {
            for (unsigned index = 0; index < SAMPLES_PER_PAIR; ++index) {
                if (pin_to(source) == -1) {
                    perror("D1 source runmask");
                    return 1;
                }
                const unsigned actual_source = SchedGetCpuNum();
                const clock_stamp_t start = sample_clocks();
                if (pin_to(target) == -1) {
                    perror("D1 target runmask");
                    return 1;
                }
                int status = wait_for_pulse_deadline(&pulse, start.after + 20000000ULL);
                if (status) {
                    fprintf(stderr, "D1 pulse wait: %d\n", status);
                    return 1;
                }
                const clock_stamp_t end = sample_clocks();
                const unsigned actual_target = SchedGetCpuNum();
                printf("%u,%u,%u,%u,%llu,%llu,%llu,%llu,%llu,%llu,%llu\n",
                       source, target, actual_source, actual_target,
                       (unsigned long long)start.before, (unsigned long long)start.cycles,
                       (unsigned long long)start.after, (unsigned long long)end.before,
                       (unsigned long long)end.cycles, (unsigned long long)end.after,
                       (unsigned long long)hz);
            }
        }
    }
    deadline_pulse_close(&pulse);
    return fflush(stdout) != 0;
}
