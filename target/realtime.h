#ifndef CHAOSLAB_REALTIME_H
#define CHAOSLAB_REALTIME_H

#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <sys/neutrino.h>
#include <time.h>

#include "chaos_proto.h"

enum {
    COMMAND_IPC_BUDGET_NS = 10000000,
    CONTROL_IPC_BUDGET_NS = 250000000,
    DEADLINE_PULSE_CODE = _PULSE_CODE_MINAVAIL,
};

static inline int configure_fifo(const char *role, int requested)
{
    struct sched_param settings = { .sched_priority = requested };
    int policy = 0;
    int rc = pthread_setschedparam(pthread_self(), SCHED_FIFO, &settings);
    if (rc == 0)
        rc = pthread_getschedparam(pthread_self(), &policy, &settings);
    if (rc != 0 || policy != SCHED_FIFO || settings.sched_priority != requested) {
        fprintf(stderr, "%s: scheduling denied or mismatched (status=%d policy=%d priority=%d)\n",
                role, rc, policy, settings.sched_priority);
        return -1;
    }
    printf("%s scheduling: FIFO priority=%d\n", role, settings.sched_priority);
    return 0;
}

static inline int send_with_timeout(int coid, const void *message, size_t size,
                                    void *reply, size_t reply_size, uint64_t budget)
{
    uint64_t deadline = now_ns() + budget;
    if (TimerTimeout(CLOCK_MONOTONIC,
                     TIMER_ABSTIME | _NTO_TIMEOUT_SEND | _NTO_TIMEOUT_REPLY,
                     NULL, &deadline, NULL) == -1)
        return -1;
    return MsgSend(coid, message, size, reply, reply_size);
}

typedef struct {
    int channel;
    int connection;
    timer_t timer;
} deadline_pulse_t;

static inline void deadline_pulse_close(deadline_pulse_t *pulse)
{
    if (pulse->timer != -1)
        TimerDestroy(pulse->timer);
    if (pulse->connection != -1)
        ConnectDetach(pulse->connection);
    if (pulse->channel != -1)
        ChannelDestroy(pulse->channel);
}

static inline int deadline_pulse_open(deadline_pulse_t *pulse)
{
    *pulse = (deadline_pulse_t){ .channel = -1, .connection = -1, .timer = -1 };
    struct sched_param settings = {0};
    int policy = 0;
    int status = pthread_getschedparam(pthread_self(), &policy, &settings);
    if (status != 0 || policy != SCHED_FIFO || settings.sched_priority <= 0)
        return status ? status : EINVAL;
    pulse->channel = ChannelCreate(_NTO_CHF_PRIVATE);
    if (pulse->channel != -1)
        pulse->connection = ConnectAttach(0, 0, pulse->channel, _NTO_SIDE_CHANNEL, 0);
    if (pulse->connection != -1) {
        struct sigevent event;
        SIGEV_PULSE_INIT(&event, pulse->connection, settings.sched_priority,
                        DEADLINE_PULSE_CODE, 0);
        pulse->timer = TimerCreate(CLOCK_MONOTONIC, &event);
    }
    if (pulse->timer == -1) {
        int error = errno;
        deadline_pulse_close(pulse);
        return error;
    }
    return 0;
}

static inline int wait_for_pulse_deadline(deadline_pulse_t *pulse, uint64_t deadline)
{
    struct _itimer expiration = { .nsec = deadline };
    if (TimerSettime(pulse->timer, TIMER_ABSTIME, &expiration, NULL) == -1)
        return errno;
    uint64_t receive_deadline = deadline + COMMAND_IPC_BUDGET_NS;
    struct _pulse event;
    int rc;
    do {
        if (TimerTimeout(CLOCK_MONOTONIC, TIMER_ABSTIME | _NTO_TIMEOUT_RECEIVE,
                         NULL, &receive_deadline, NULL) == -1)
            return errno;
        rc = MsgReceivePulse(pulse->channel, &event, sizeof event, NULL);
    } while (rc == -1 && errno == EINTR);
    if (rc == -1)
        return errno;
    return event.code == DEADLINE_PULSE_CODE ? 0 : EPROTO;
}

#endif
