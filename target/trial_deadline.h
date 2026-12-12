#ifndef TRIAL_DEADLINE_H
#define TRIAL_DEADLINE_H

#include <stdlib.h>
#include "realtime.h"

static inline int wait_until_trial_time(uint64_t deadline)
{
    if (deadline > UINT64_MAX - COMMAND_IPC_BUDGET_NS)
        return EINVAL;
    deadline_pulse_t pulse;
    int rc = deadline_pulse_open(&pulse);
    if (rc == 0) {
        rc = wait_for_pulse_deadline(&pulse, deadline);
        deadline_pulse_close(&pulse);
    }
    return rc;
}

static inline int wait_for_trial_deadline(const char *value, uint64_t offset_ns)
{
    char *end;
    errno = 0;
    uint64_t deadline = strtoull(value, &end, 10);
    if (*value < '0' || *value > '9' || *end || errno ||
        deadline > UINT64_MAX - offset_ns)
        return EINVAL;
    return wait_until_trial_time(deadline + offset_ns);
}

#endif
