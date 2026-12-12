/* motor.c - the safety-critical part.
 * Rule: if no drive command arrives for STALE_TIMEOUT_MS, go to STOPPED.
 *   buggy build: STALE_TIMEOUT_MS = 100  (too slow: breaks the 50 ms rule)
 *   fixed build: STALE_TIMEOUT_MS = 30
 * No printing and no file writing while running (that would disturb timing).
 * The log is kept in memory and written to /tmp/motor.csv on MSG_DUMP. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <unistd.h>
#include <pthread.h>
#include <stdatomic.h>
#include <sched.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include "chaos_proto.h"

#ifndef STALE_TIMEOUT_MS
#define STALE_TIMEOUT_MS 30
#endif
#define TICK_NS 10000000ULL  /* 10 milliseconds */
#define RESUME_AFTER  5          /* fresh commands needed to leave STOPPED */
#define MOTOR_PRIO    50
#define LOG_MAX       200000
#define LOG_PATH      "/tmp/motor.csv"

enum { EV_CMD_RX = 1, EV_STOP = 2, EV_RESUME = 3, EV_MARKER = 4, EV_TICK_LATE = 5, EV_TICK_MISSED = 6 };
static const char *EV_NAME[] = { "?", "CMD_RX", "STOP", "RESUME", "MARKER", "TICK_LATE", "TICK_MISSED" };

typedef struct { uint64_t t; uint32_t ev; uint32_t a; uint64_t b; } log_row_t;
static log_row_t g_log[LOG_MAX];
static size_t    g_n = 0;
static uint64_t  g_dropped = 0;
static pthread_mutex_t g_log_mutex = PTHREAD_MUTEX_INITIALIZER;
static atomic_bool g_tick_running = ATOMIC_VAR_INIT(0);
static pthread_t g_tick_thread;
static int g_tick_started = 0;

static inline void log_ev(uint64_t t, uint32_t ev,
                          uint32_t a, uint64_t b)
{
    pthread_mutex_lock(&g_log_mutex);

    if (g_n < LOG_MAX) {
        g_log[g_n].t = t;
        g_log[g_n].ev = ev;
        g_log[g_n].a = a;
        g_log[g_n].b = b;
        g_n++;
    } else {
        g_dropped++;
    }

    pthread_mutex_unlock(&g_log_mutex);
}


static pthread_mutex_t g_state_mutex = PTHREAD_MUTEX_INITIALIZER;

enum { MOTOR_STOPPED, MOTOR_RUNNING };

static int g_state = MOTOR_STOPPED;
static int g_fresh = 0;
static int32_t g_speed = 0;
static uint64_t g_last_cmd = 0;

static void enforce_stale(void)
{
    const uint64_t timeout =
        (uint64_t)STALE_TIMEOUT_MS * 1000000ULL;

    pthread_mutex_lock(&g_state_mutex);

    /*
     * Read the clock AFTER acquiring the mutex.
     * This includes any delay waiting for the lock.
     */
    uint64_t checked = now_ns();

    if (g_state == MOTOR_RUNNING &&
        checked >= g_last_cmd &&
        checked - g_last_cmd >= timeout) {

        g_state = MOTOR_STOPPED;
        g_speed = 0;
        g_fresh = 0;

        /*
         * Timestamp the completed simulated STOP
         * state transition, not the start of the check.
         */
        uint64_t stopped_at = now_ns();

        log_ev(
            stopped_at,
            EV_STOP,
            1,
            stopped_at - g_last_cmd
        );
    }

    pthread_mutex_unlock(&g_state_mutex);
}

/*
 * Dedicated 10 ms timing thread.
 *
 * Uses absolute deadlines so delays do not accumulate.
 * Records actual wake-up lateness in nanoseconds.
 */
static void *tick_worker(void *arg)
{
    (void)arg;

    uint64_t next = now_ns() + TICK_NS;

    while (atomic_load(&g_tick_running)) {
        struct timespec deadline = {
            .tv_sec = (time_t)(next / 1000000000ULL),
            .tv_nsec = (long)(next % 1000000000ULL)
        };

        int rc;

        do {
            rc = clock_nanosleep(
                CLOCK_MONOTONIC,
                TIMER_ABSTIME,
                &deadline,
                NULL
            );
        } while (rc == EINTR);

        if (!atomic_load(&g_tick_running))
            break;

        if (rc != 0)
            break;

        uint64_t actual = now_ns();
        uint64_t late = actual > next ? actual - next : 0;

        /* Independent high-priority safety watchdog. */
        enforce_stale();

        /*
         * Record exactly one actual wake-up.
         * b = lateness in nanoseconds.
         */
        log_ev(actual, EV_TICK_LATE, 0, late);

        /*
         * Count additional periodic deadlines that passed
         * before this wake-up.
         *
         * a = number of missed additional deadlines.
         * b = lateness of the observed wake-up.
         */
        uint64_t missed = late / TICK_NS;

        if (missed > 0) {
            log_ev(actual, EV_TICK_MISSED,
                   (uint32_t)missed, late);
        }

        /*
         * Advance to the first future deadline.
         * Do not generate artificial catch-up wake-ups.
         */
        next += (missed + 1) * TICK_NS;

        /*
         * If several deadlines were missed, preserve
         * the lateness of the next scheduled tick.
         */
    }

    return NULL;
}

static void stop_tick(void)
{
    if (!g_tick_started)
        return;

    atomic_store(&g_tick_running, 0);
    pthread_join(g_tick_thread, NULL);
    g_tick_started = 0;
}

static int dump_log(void)
{
    FILE *f = fopen(LOG_PATH, "w");
    if (!f) return -1;
    fprintf(f, "t_ns,event,a,b\n");
    for (size_t i = 0; i < g_n; i++)
        fprintf(f, "%llu,%s,%u,%llu\n", (unsigned long long)g_log[i].t,
                EV_NAME[g_log[i].ev], g_log[i].a, (unsigned long long)g_log[i].b);
    fclose(f);
    if (g_dropped) fprintf(stderr, "motor: WARNING %llu log rows dropped\n", (unsigned long long)g_dropped);
    return (int)g_n;
}

typedef union {
    uint32_t     type;
    struct _pulse pulse;
    cmd_msg_t    cmd;
    marker_msg_t marker;
    ctl_msg_t    ctl;
} recv_msg_t;


int main(void)
{
    struct sched_param sp;
    memset(&sp, 0, sizeof sp);

    sp.sched_priority = MOTOR_PRIO;

    if (pthread_setschedparam(
            pthread_self(), SCHED_FIFO, &sp) != 0) {
        perror("motor: setschedparam");
    }

    name_attach_t *att = name_attach(NULL, MOTOR_NAME, 0);

    if (!att) {
        perror("motor: name_attach");
        return 1;
    }

    printf("motor watchdog: stale timeout %d ms\n",
           STALE_TIMEOUT_MS);
    fflush(stdout);

    const uint64_t T =
        (uint64_t)STALE_TIMEOUT_MS * 1000000ULL;

    int running = 1;

    atomic_store(&g_tick_running, 1);

    int tick_rc = pthread_create(
        &g_tick_thread, NULL, tick_worker, NULL
    );

    if (tick_rc != 0) {
        fprintf(stderr,
                "motor: tick thread failed: %d\n", tick_rc);

        name_detach(att, 0);
        return 1;
    }

    g_tick_started = 1;

    while (running) {

        uint64_t now = now_ns();

        /* Main-thread backup safety check. */
        enforce_stale();

        uint64_t wait = T;

        pthread_mutex_lock(&g_state_mutex);

        if (g_state == MOTOR_RUNNING) {
            uint64_t deadline = g_last_cmd + T;

            if (deadline > now)
                wait = deadline - now;
            else
                wait = 1000;
        }

        pthread_mutex_unlock(&g_state_mutex);

        if (wait < 1000)
            wait = 1000;

        TimerTimeout(
            CLOCK_MONOTONIC,
            _NTO_TIMEOUT_RECEIVE,
            NULL,
            &wait,
            NULL
        );

        recv_msg_t m;

        int rcvid = MsgReceive(
            att->chid, &m, sizeof m, NULL
        );

        uint64_t t = now_ns();

        if (rcvid == -1) {
            if (errno == ETIMEDOUT || errno == EINTR)
                continue;

            perror("motor: MsgReceive");
            break;
        }

        if (rcvid == 0) {
            if (m.pulse.code == _PULSE_CODE_DISCONNECT)
                ConnectDetach(m.pulse.scoid);

            continue;
        }

        reply_t rep = {0, 0};

        switch (m.type) {

        case MSG_CMD:

            /*
             * Check the OLD command deadline before
             * accepting the new command.
             */
            enforce_stale();

            pthread_mutex_lock(&g_state_mutex);

            g_last_cmd = t;

            log_ev(t, EV_CMD_RX, m.cmd.seq, 0);

            if (g_state == MOTOR_STOPPED) {

                if (++g_fresh >= RESUME_AFTER) {
                    g_state = MOTOR_RUNNING;
                    g_speed = m.cmd.speed_mm_s;

                    log_ev(t, EV_RESUME, 0, 0);
                }

            } else {
                g_speed = m.cmd.speed_mm_s;
            }

            pthread_mutex_unlock(&g_state_mutex);

            MsgReply(rcvid, EOK, &rep, sizeof rep);
            break;

        case MSG_MARKER:
            log_ev(
                t, EV_MARKER,
                m.marker.fault_id,
                m.marker.t_fault_ns
            );

            MsgReply(rcvid, EOK, &rep, sizeof rep);
            break;

        case MSG_DUMP:
            stop_tick();

            rep.value = (uint32_t)dump_log();

            MsgReply(rcvid, EOK, &rep, sizeof rep);
            break;

        case MSG_SHUTDOWN:
            stop_tick();

            rep.value = (uint32_t)dump_log();

            MsgReply(rcvid, EOK, &rep, sizeof rep);

            running = 0;
            break;

        default:
            rep.status = 1;

            MsgReply(rcvid, EOK, &rep, sizeof rep);
            break;
        }
    }

    stop_tick();

    name_detach(att, 0);
    return 0;
}
