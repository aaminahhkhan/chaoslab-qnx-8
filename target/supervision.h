#ifndef CHAOSLAB_SUPERVISION_H
#define CHAOSLAB_SUPERVISION_H

#include <limits.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdlib.h>
#include <sys/types.h>
#include "dual_clock.h"
#include "realtime.h"

enum {
    SUPERVISOR_PRIORITY = 60,
    ROBOT_PRIORITY = 30,
    COMMAND_SOURCE_PRIORITY = 25,
    SUPERVISOR_PERIOD_NS = 5000000,
    ROBOT_PERIOD_NS = 10000000,
    HEARTBEAT_BUDGET_NS = 25000000,
    ACTUATOR_COMMAND_BUDGET_NS = 40000000,
    HEALTHY_BASELINE_NS = 2000000000,
    SUPERVISION_TICK = _PULSE_CODE_MINAVAIL,
    ACTUATOR_ABI = 0x434c5302,
    ACTUATOR_MAX_STOPS = 64,
};

enum actuator_mode { ACTUATOR_STOPPED, ACTUATOR_RUNNING, SAFE_ESTOP };
enum stop_cause { CAUSE_NONE, CAUSE_HEARTBEAT, CAUSE_COMMAND, CAUSE_SUPERVISOR, CAUSE_INJECTOR_LOSS };
enum supervision_kind { SUPERVISION_COMMAND = 0x5100, SUPERVISION_HEARTBEAT };
typedef struct {
    uint32_t kind;
    uint32_t sequence;
    uint64_t sent_ns;
    uint64_t command_ns;
} supervision_frame_t;

typedef struct {
    unsigned cause;
    clock_stamp_t decision;
} actuator_stop_t;

typedef struct {
    uint32_t abi;
    int owner_pid;
    uint64_t cycles_per_sec;
    /* Only the supervisor writes. Published entries are immutable across
       reset and re-arm. A release-store to mode latches the physical model. */
    _Atomic unsigned mode;
    _Atomic unsigned stop_count;
    actuator_stop_t stops[ACTUATOR_MAX_STOPS];
} simulated_actuator_t;

static inline actuator_stop_t actuator_latest_stop(const simulated_actuator_t *actuator)
{
    const unsigned count = atomic_load_explicit(&actuator->stop_count, memory_order_acquire);
    return count && count <= ACTUATOR_MAX_STOPS ? actuator->stops[count - 1] :
           (actuator_stop_t){0};
}

static inline timer_t supervision_periodic_timer(int chid, int priority, uint64_t period)
{
    const int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1)
        return -1;
    struct sigevent event;
    SIGEV_PULSE_INIT(&event, coid, priority, SUPERVISION_TICK, 0);
    const timer_t timer = TimerCreate(CLOCK_MONOTONIC, &event);
    if (timer != -1) {
        const struct _itimer arm = { .nsec = now_ns() + period, .interval_nsec = period };
        if (TimerSettime(timer, TIMER_ABSTIME, &arm, NULL) == 0)
            return timer;
        TimerDestroy(timer);
    }
    ConnectDetach(coid);
    return -1;
}

static inline int supervision_parse_id(const char *value)
{
    char *tail;
    errno = 0;
    long number = strtol(value, &tail, 10);
    if (errno || *value < '0' || *value > '9' || *tail || number < 0 || number > INT_MAX)
        return -1;
    return (int)number;
}

static inline bool supervision_fresh(uint64_t now, uint64_t stamp, uint64_t budget)
{
    return stamp && stamp <= now && now - stamp < budget;
}

#endif
