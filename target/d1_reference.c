/*
 * ChaosLab D1: independent QNX timing reference.
 *
 * Server receives a marker from a client, waits for a requested
 * delay, records the actual stop timestamp, and saves a CSV.
 *
 * This tests target-side clock, QNX messaging, logging and analysis.
 * It does not establish hardware timing guarantees.
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
#include <signal.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include <sys/syspage.h>
#include "chaos_proto.h"
#include "trial_deadline.h"

#define D1_NAME "chaos_d1_reference"
#define D1_WAIT_READY UINT32_C(0x44315244)
#define D1_LOG "chaos_d1.csv"

static void usage(void)
{
    fprintf(stderr,
        "Usage: d1_reference server DELAY_MS [sleep|hrt|counter] | mark [DEADLINE_NS] | mark-gated | dump | shutdown\n");
}

static void note_worker(const struct _pulse *pulse, unsigned *ready)
{
    if (pulse->code == _PULSE_CODE_DISCONNECT)
        ConnectDetach(pulse->scoid);
    else if (pulse->code == _PULSE_CODE_MINAVAIL &&
             (pulse->value.sival_int == 1 || pulse->value.sival_int == 2))
        *ready |= 1u << (pulse->value.sival_int - 1);
}

static int await_workers(int chid, unsigned *ready)
{
    const uint64_t deadline = now_ns() + 1000000000ULL;
    while (*ready != 3) {
        if (TimerTimeout(CLOCK_MONOTONIC, TIMER_ABSTIME | _NTO_TIMEOUT_RECEIVE,
                         NULL, &deadline, NULL) == -1)
            return -1;
        struct _pulse pulse;
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) == -1) {
            if (errno == EINTR)
                continue;
            return -1;
        }
        note_worker(&pulse, ready);
    }
    return 0;
}

enum { D1_TIMER_PULSE = _PULSE_CODE_MINAVAIL + 1 };
enum reference_mode { REFERENCE_SLEEP, REFERENCE_HRT, REFERENCE_COUNTER };

struct reference_timer {
    int channel;
    int connection;
    int timer;
};

static void close_reference_timer(const struct reference_timer *timer)
{
    if (timer->timer != -1)
        TimerDestroy(timer->timer);
    if (timer->connection != -1)
        ConnectDetach(timer->connection);
    if (timer->channel != -1)
        ChannelDestroy(timer->channel);
}

static int open_reference_timer(struct reference_timer *timer)
{
    timer->channel = ChannelCreate(_NTO_CHF_PRIVATE);
    if (timer->channel == -1)
        return -1;
    timer->connection = ConnectAttach(0, 0, timer->channel, _NTO_SIDE_CHANNEL, 0);
    if (timer->connection == -1)
        return -1;

    struct sigevent event;
    SIGEV_PULSE_INIT(&event, timer->connection, SIGEV_PULSE_PRIO_INHERIT, D1_TIMER_PULSE, 0);
    timer->timer = TimerCreate(CLOCK_MONOTONIC, &event);
    if (timer->timer == -1)
        return -1;
    const struct _itimer tolerance = { .nsec = 1 };
    return TimerSettime(timer->timer, TIMER_TOLERANCE, &tolerance, NULL);
}

static int wait_for_reference(const struct reference_timer *timer, enum reference_mode mode,
                              uint64_t start, unsigned delay_ms)
{
    const uint64_t delay_ns = (uint64_t)delay_ms * 1000000ULL;
    if (mode == REFERENCE_COUNTER) {
        const uint64_t frequency = SYSPAGE_ENTRY(qtime)->cycles_per_sec;
        if (!frequency) {
            errno = EINVAL;
            return -1;
        }
        const uint64_t cycles = frequency / 1000 * delay_ms
                              + (frequency % 1000 * delay_ms + 999) / 1000;
        const uint64_t counter_start = ClockCycles();
        while (ClockCycles() - counter_start < cycles) {
            /* Bounded diagnostic control, kept out of the watchdog. */
        }
        return 0;
    }
    if (mode == REFERENCE_SLEEP) {
        struct timespec requested = {
            .tv_sec = delay_ms / 1000,
            .tv_nsec = (long)(delay_ms % 1000) * 1000000L
        };
        struct timespec remaining;
        while (nanosleep(&requested, &remaining) == -1) {
            if (errno != EINTR)
                return -1;
            requested = remaining;
        }
        return 0;
    }

    const struct _itimer expiry = { .nsec = start + delay_ns };
    if (TimerSettime(timer->timer, TIMER_ABSTIME, &expiry, NULL) == -1)
        return -1;

    const uint64_t receive_deadline = expiry.nsec + 500000000ULL;
    struct _pulse pulse;
    for (;;) {
        if (TimerTimeout(CLOCK_MONOTONIC, TIMER_ABSTIME | _NTO_TIMEOUT_RECEIVE,
                         NULL, &receive_deadline, NULL) == -1)
            return -1;
        if (MsgReceivePulse(timer->channel, &pulse, sizeof pulse, NULL) != -1) {
            if (pulse.code == D1_TIMER_PULSE)
                return 0;
            errno = EPROTO;
            return -1;
        }
        if (errno != EINTR)
            return -1;
    }
}

static int server(unsigned delay_ms, enum reference_mode mode)
{
    name_attach_t *att = name_attach(NULL, D1_NAME, 0);
    if (!att) {
        perror("D1 name_attach");
        return 1;
    }

    struct reference_timer timer = { .channel = -1, .connection = -1, .timer = -1 };
    if (mode == REFERENCE_HRT && open_reference_timer(&timer) == -1) {
        perror("D1 high-resolution timer setup");
        close_reference_timer(&timer);
        name_detach(att, 0);
        return 1;
    }

    printf("D1 server ready, requested delay=%u ms mode=%s\n",
           delay_ms, mode == REFERENCE_HRT ? "hrt" : mode == REFERENCE_COUNTER ? "counter" : "sleep");
    fflush(stdout);

    uint64_t marker_t0 = 0;
    uint64_t marker_rx = 0;
    uint64_t stop_t = 0;
    int measured = 0;
    unsigned ready = 0;

    for (;;) {
        union {
            uint32_t type;
            struct _pulse pulse;
            marker_msg_t marker;
            ctl_msg_t control;
        } msg;

        rcvid_t rcvid = MsgReceive(att->chid, &msg, sizeof(msg), NULL);

        if (rcvid == -1) {
            if (errno == EINTR) continue;
            perror("D1 MsgReceive");
            break;
        }

        if (rcvid == 0) {
            note_worker(&msg.pulse, &ready);
            continue;
        }

        reply_t reply = {0, 0};

        if (msg.type == D1_WAIT_READY) {
            if (await_workers(att->chid, &ready) == -1)
                reply.status = 1;
            ready = 0;
            MsgReply(rcvid, EOK, &reply, sizeof(reply));
        }
        else if (msg.type == MSG_MARKER) {
            marker_rx = now_ns();
            marker_t0 = msg.marker.t_fault_ns;

            if (wait_for_reference(&timer, mode, marker_rx, delay_ms) == -1) {
                perror("D1 reference wait");
                reply.status = 1;
            }

            stop_t = now_ns();
            measured = (reply.status == 0);

            MsgReply(rcvid, EOK, &reply, sizeof(reply));
        }
        else if (msg.type == MSG_DUMP) {
            FILE *f = fopen(D1_LOG, "w");

            if (!f || !measured) {
                reply.status = 1;
            } else {
                fprintf(f, "t_ns,event,a,b\n");
                fprintf(f, "%llu,MARKER,1,%llu\n",
                    (unsigned long long)marker_rx,
                    (unsigned long long)marker_t0);
                fprintf(f, "%llu,STOP,1,0\n",
                    (unsigned long long)stop_t);
                int failed = ferror(f);
                if (fclose(f) != 0 || failed)
                    reply.status = 1;
            }

            if (f && !measured) fclose(f);

            MsgReply(rcvid, EOK, &reply, sizeof(reply));
        }
        else if (msg.type == MSG_SHUTDOWN) {
            MsgReply(rcvid, EOK, &reply, sizeof(reply));
            break;
        }
        else {
            reply.status = 1;
            MsgReply(rcvid, EOK, &reply, sizeof(reply));
        }
    }

    close_reference_timer(&timer);
    name_detach(att, 0);
    return 0;
}

static int client(uint32_t type, const char *deadline, int gated)
{
    int coid = name_open(D1_NAME, 0);

    if (coid == -1) {
        perror("D1 name_open");
        return 1;
    }

    if (deadline) {
        int status = wait_for_trial_deadline(deadline, 0);
        if (status != 0) {
            fprintf(stderr, "D1 marker deadline failed: %d\n", status);
            name_close(coid);
            return 1;
        }
    }

    reply_t reply = {0, 0};
    if (gated) {
        ctl_msg_t gate = { .type = D1_WAIT_READY };
        if (MsgSend(coid, &gate, sizeof(gate), &reply, sizeof(reply)) == -1 || reply.status != 0) {
            fprintf(stderr, "D1 did not confirm both workers before the gate deadline\n");
            name_close(coid);
            return 1;
        }
    }
    int rc;

    if (type == MSG_MARKER) {
        marker_msg_t msg = {0};
        msg.type = MSG_MARKER;
        msg.fault_id = 1;
        msg.t_fault_ns = now_ns();

        rc = MsgSend(coid, &msg, sizeof(msg),
                     &reply, sizeof(reply));
    } else {
        ctl_msg_t msg = {0};
        msg.type = type;

        rc = MsgSend(coid, &msg, sizeof(msg),
                     &reply, sizeof(reply));
    }

    name_close(coid);

    if (rc == -1 || reply.status != 0) {
        fprintf(stderr, "D1 operation failed\n");
        return 1;
    }

    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        usage();
        return 2;
    }

    if (strcmp(argv[1], "server") == 0) {
        if (argc != 3 && (argc != 4 || (strcmp(argv[3], "sleep") && strcmp(argv[3], "hrt")
                                         && strcmp(argv[3], "counter")))) {
            usage();
            return 2;
        }

        char *end = NULL;
        unsigned long delay = strtoul(argv[2], &end, 10);

        if (!end || *end || delay == 0 || delay > 1000) {
            fprintf(stderr, "Invalid delay\n");
            return 2;
        }

        enum reference_mode mode = REFERENCE_SLEEP;
        if (argc == 4 && strcmp(argv[3], "hrt") == 0)
            mode = REFERENCE_HRT;
        if (argc == 4 && strcmp(argv[3], "counter") == 0)
            mode = REFERENCE_COUNTER;
        if (mode == REFERENCE_COUNTER && delay > 200) {
            fprintf(stderr, "Counter diagnostics are limited to 200 ms\n");
            return 2;
        }
        return server((unsigned)delay, mode);
    }

    if (strcmp(argv[1], "mark") == 0 && argc <= 3)
        return client(MSG_MARKER, argc == 3 ? argv[2] : NULL, 0);

    if (strcmp(argv[1], "mark-gated") == 0 && argc == 2)
        return client(MSG_MARKER, NULL, 1);

    if (strcmp(argv[1], "dump") == 0)
        return client(MSG_DUMP, NULL, 0);

    if (strcmp(argv[1], "shutdown") == 0)
        return client(MSG_SHUTDOWN, NULL, 0);

    usage();
    return 2;
}
