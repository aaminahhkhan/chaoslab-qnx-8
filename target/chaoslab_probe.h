/* chaoslab_probe.h - level 1 adapter for ChaosLab. Include this and call chaoslab_probe_safe_state() once, at the
 * moment your process enters its safe state (stops the actuator, drops to the fallback, and so on).
 * It writes one line with both clocks (CLOCK_MONOTONIC and ClockCycles) to stdout:
 *     CHAOSLAB_PROBE hz=<cycles/s> before=<ns> cycles=<cycles> after=<ns>
 * ChaosLab reads that line from your process's log. A probe that never fires gives INCONCLUSIVE, never PASS.
 * Self-contained: it needs only QNX headers. */
#ifndef CHAOSLAB_PROBE_H
#define CHAOSLAB_PROBE_H
#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>

static inline uint64_t chaoslab_probe_now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

static inline void chaoslab_probe_safe_state(void)
{
    uint64_t before = chaoslab_probe_now_ns();
    uint64_t cycles = ClockCycles();
    uint64_t after = chaoslab_probe_now_ns();
    printf("CHAOSLAB_PROBE hz=%llu before=%llu cycles=%llu after=%llu\n",
           (unsigned long long)SYSPAGE_ENTRY(qtime)->cycles_per_sec, (unsigned long long)before,
           (unsigned long long)cycles, (unsigned long long)after);
    fflush(stdout);
}
#endif
