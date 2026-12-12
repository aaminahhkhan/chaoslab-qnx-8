#ifndef CHAOSLAB_DUAL_CLOCK_H
#define CHAOSLAB_DUAL_CLOCK_H

#include <sys/neutrino.h>
#include <sys/syspage.h>
#include "chaos_proto.h"

typedef struct {
    uint64_t before;
    uint64_t cycles;
    uint64_t after;
} clock_stamp_t;

static inline clock_stamp_t sample_clocks(void)
{
    clock_stamp_t sample;
    sample.before = now_ns();
    sample.cycles = ClockCycles();
    sample.after = now_ns();
    return sample;
}

static inline uint64_t cycle_frequency(void)
{
    return SYSPAGE_ENTRY(qtime)->cycles_per_sec;
}

#endif
