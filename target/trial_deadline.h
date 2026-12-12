#ifndef TRIAL_DEADLINE_H
#define TRIAL_DEADLINE_H

#include <errno.h>
#include <stdint.h>
#include <stdlib.h>
#include <time.h>

static inline int wait_for_trial_deadline(const char *value, uint64_t offset_ns)
{
    char *end;
    errno = 0;
    uint64_t deadline = strtoull(value, &end, 10);
    if (*value < '0' || *value > '9' || *end || errno ||
        deadline > UINT64_MAX - offset_ns) {
        return EINVAL;
    }
    deadline += offset_ns;
    const struct timespec wake = {
        .tv_sec = deadline / 1000000000ULL,
        .tv_nsec = deadline % 1000000000ULL,
    };
    int rc;
    do {
        rc = clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &wake, NULL);
    } while (rc == EINTR);
    return rc;
}

#endif
