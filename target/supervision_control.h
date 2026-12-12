#ifndef CHAOSLAB_SUPERVISION_CONTROL_H
#define CHAOSLAB_SUPERVISION_CONTROL_H

#include <string.h>
#include "supervision.h"

/* Control uses the native frame's final field as the capability, never as
   a command timestamp. Roles stay on the existing fixed-priority channel. */
enum {
    SUPERVISION_ARM = 0x5110,
    SUPERVISION_RENEW,
    SUPERVISION_DISARM,
    SUPERVISION_RESET,
    INJECTOR_LEASE_NS = 25000000,
    INJECTOR_PRIORITY = 45,
};

static inline uint64_t supervision_capability(const char *value)
{
    char *tail;
    errno = 0;
    unsigned long long result = strtoull(value, &tail, 16);
    return errno || strlen(value) != 16 || *tail ? 0 : result;
}

static inline int supervision_control(int connection, unsigned kind, uint64_t capability)
{
    const supervision_frame_t frame = {
        .kind = kind, .sent_ns = now_ns(), .command_ns = capability,
    };
    return send_with_timeout(connection, &frame, sizeof frame, NULL, 0, COMMAND_IPC_BUDGET_NS);
}

#endif
