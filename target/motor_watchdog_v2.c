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
#include <signal.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#ifdef CHAOSLAB_TRACE_WATCHDOG
#include <sys/trace.h>
#endif
#include "realtime.h"
#include "supervision.h"

#ifndef STALE_TIMEOUT_MS
#define STALE_TIMEOUT_MS 30
#endif
#define TICK_NS 10000000ULL  /* 10 milliseconds */
#define RESUME_AFTER  5          /* fresh commands needed to leave STOPPED */
#define MOTOR_PRIO    50
#ifndef WATCHDOG_PRIO
#define WATCHDOG_PRIO MOTOR_PRIO
#endif
#define LOG_MAX       200000
#ifndef LOG_PATH
#define LOG_PATH      "/tmp/motor.csv"
#endif
#define STALE_NS      ((uint64_t)STALE_TIMEOUT_MS * 1000000ULL)

enum { EV_CMD_RX = 1, EV_STOP = 2, EV_RESUME = 3, EV_MARKER = 4, EV_TICK_LATE = 5, EV_TICK_MISSED = 6, EV_TRACE_ANCHOR, EV_WATCHDOG_ERROR, EV_STOP_CYCLES, EV_STOP_MONO_BEFORE, EV_MAIN_LATE };
static const char *EV_NAME[] = { "?", "CMD_RX", "STOP", "RESUME", "MARKER", "TICK_LATE", "TICK_MISSED", "TRACE_ANCHOR", "WATCHDOG_ERROR", "STOP_CYCLES", "STOP_MONO_BEFORE", "MAIN_LATE" };

typedef struct { uint64_t t; uint32_t ev; uint32_t a; uint64_t b; } log_row_t;
static log_row_t g_log[LOG_MAX];
static size_t    g_n = 0;
static uint64_t  g_dropped = 0;
static pthread_mutex_t g_log_mutex = PTHREAD_MUTEX_INITIALIZER;
static atomic_bool g_tick_running = ATOMIC_VAR_INIT(0);
static pthread_t g_tick_thread;
static int g_tick_started = 0;
static atomic_int g_tick_error = ATOMIC_VAR_INIT(0);

enum { WATCHDOG_PULSE = _PULSE_CODE_MINAVAIL };
static int g_tick_channel = -1;
static int g_tick_connection = -1;
static int g_tick_timer = -1;

static void destroy_tick_timer(void)
{
    if (g_tick_timer != -1)
        TimerDestroy(g_tick_timer);
    if (g_tick_connection != -1)
        ConnectDetach(g_tick_connection);
    if (g_tick_channel != -1)
        ChannelDestroy(g_tick_channel);

    g_tick_timer = g_tick_connection = g_tick_channel = -1;
}

static int create_tick_timer(void)
{
    g_tick_channel = ChannelCreate(_NTO_CHF_PRIVATE);
    if (g_tick_channel == -1)
        return errno;
    g_tick_connection = ConnectAttach(0, 0, g_tick_channel, _NTO_SIDE_CHANNEL, 0);
    if (g_tick_connection == -1)
        return errno;

    struct sigevent event;
    SIGEV_PULSE_INIT(&event, g_tick_connection, WATCHDOG_PRIO, WATCHDOG_PULSE, 0);
    g_tick_timer = TimerCreate(CLOCK_MONOTONIC, &event);
    return g_tick_timer == -1 ? errno : 0;
}

static int wait_for_tick(uint64_t next)
{
    struct _itimer deadline = { .nsec = next };
    if (TimerSettime(g_tick_timer, TIMER_ABSTIME, &deadline, NULL) == -1)
        return errno;

    struct _pulse pulse;
    int rc;
    const uint64_t receive_deadline = next + TICK_NS;
    do {
        /* A missing pulse must fail closed instead of blocking shutdown indefinitely. */
        if (TimerTimeout(CLOCK_MONOTONIC, TIMER_ABSTIME | _NTO_TIMEOUT_RECEIVE,
                         NULL, &receive_deadline, NULL) == -1)
            return errno;
        rc = MsgReceivePulse(g_tick_channel, &pulse, sizeof pulse, NULL);
    } while (rc == -1 && errno == EINTR);
    if (rc == -1)
        return errno;
    return pulse.code == WATCHDOG_PULSE ? 0 : EPROTO;
}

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
static int g_supervisor = -1;

/* Caller holds g_state_mutex. */
static void stop_motor(void)
{
    if (g_state == MOTOR_RUNNING) {
        uint64_t before = now_ns();
        g_state = MOTOR_STOPPED;
        g_speed = 0;
        uint64_t cycles = ClockCycles();
        uint64_t stopped_at = now_ns();
        log_ev(stopped_at, EV_STOP, 1, stopped_at - g_last_cmd);
        log_ev(stopped_at, EV_STOP_CYCLES, 0, cycles);
        log_ev(stopped_at, EV_STOP_MONO_BEFORE, 0, before);
    }
    g_fresh = 0;
}

/* Use the same lock for expiry and command acceptance. */
static void enforce_stale_locked(uint64_t checked)
{
    if (g_last_cmd && checked - g_last_cmd >= STALE_NS)
        stop_motor();
}

static void enforce_stale(void)
{
    pthread_mutex_lock(&g_state_mutex);
    enforce_stale_locked(now_ns());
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

    supervision_frame_t heartbeat = { .kind = SUPERVISION_HEARTBEAT };
    uint64_t next = now_ns() + TICK_NS;
#ifdef CHAOSLAB_TRACE_WATCHDOG
    unsigned wake_count = 0;
#endif

    while (atomic_load(&g_tick_running)) {
        int rc = wait_for_tick(next);

        if (!atomic_load(&g_tick_running))
            break;

        if (rc != 0) {
            atomic_store(&g_tick_error, rc);
            pthread_mutex_lock(&g_state_mutex);
            stop_motor();
            pthread_mutex_unlock(&g_state_mutex);
            log_ev(now_ns(), EV_WATCHDOG_ERROR, (uint32_t)rc, next);
            break;
        }

        uint64_t actual = now_ns();
        uint64_t late = actual > next ? actual - next : 0;

        /* Independent high-priority safety watchdog. */
        enforce_stale();
        if (g_supervisor != -1) {
            pthread_mutex_lock(&g_state_mutex);
            heartbeat.command_ns = g_last_cmd;
            pthread_mutex_unlock(&g_state_mutex);
            heartbeat.sent_ns = now_ns();
            ++heartbeat.sequence;
            if (send_with_timeout(g_supervisor, &heartbeat, sizeof heartbeat, NULL, 0,
                                  COMMAND_IPC_BUDGET_NS) == -1) {
                atomic_store(&g_tick_error, errno);
                pthread_mutex_lock(&g_state_mutex);
                stop_motor();
                pthread_mutex_unlock(&g_state_mutex);
                break;
            }
        }

        /*
         * Record exactly one actual wake-up.
         * b = lateness in nanoseconds.
         */
        log_ev(actual, EV_TICK_LATE, 0, late);
#ifdef CHAOSLAB_TRACE_WATCHDOG
        if (wake_count++ % 100 == 0 || late > 5000000ULL) {
            char label[96];
            snprintf(label, sizeof label, "CHAOSLAB_WAKE pid=%d wake_ns=%llu",
                     (int)getpid(), (unsigned long long)actual);
            uint64_t before = now_ns();
            int trace_rc = TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, 120, label);
            uint64_t after = now_ns();
            if (trace_rc != -1)
                log_ev(before, EV_TRACE_ANCHOR, 0, after);
        }
#endif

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

    }

    return NULL;
}

static int create_tick(void)
{
    pthread_attr_t attr;
    int rc = pthread_attr_init(&attr);
    if (rc != 0)
        return rc;

    struct sched_param priority = { .sched_priority = WATCHDOG_PRIO };
    rc = pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED);
    if (rc == 0)
        rc = pthread_attr_setschedpolicy(&attr, SCHED_FIFO);
    if (rc == 0)
        rc = pthread_attr_setschedparam(&attr, &priority);
    if (rc == 0)
        rc = create_tick_timer();
    if (rc == 0)
        rc = pthread_create(&g_tick_thread, &attr, tick_worker, NULL);
    if (rc != 0)
        destroy_tick_timer();
    pthread_attr_destroy(&attr);
    return rc;
}

static void stop_tick(void)
{
    if (!g_tick_started)
        return;

    atomic_store(&g_tick_running, 0);
    pthread_join(g_tick_thread, NULL);
    destroy_tick_timer();
    g_tick_started = 0;
}

static int dump_log(void)
{
    /* The published prefix is immutable. The watchdog can append while it is written. */
    pthread_mutex_lock(&g_log_mutex);
    size_t count = g_n;
    uint64_t dropped = g_dropped;
    pthread_mutex_unlock(&g_log_mutex);

    FILE *f = fopen(LOG_PATH, "w");
    if (!f) return -1;
    fprintf(f, "t_ns,event,a,b\n");
    for (size_t i = 0; i < count; i++)
        fprintf(f, "%llu,%s,%u,%llu\n", (unsigned long long)g_log[i].t,
                EV_NAME[g_log[i].ev], g_log[i].a, (unsigned long long)g_log[i].b);
    int failed = ferror(f);
    if (fclose(f) != 0 || failed || dropped || atomic_load(&g_tick_error))
        return -1;
    return (int)count;
}

typedef union {
    uint32_t     type;
    struct _pulse pulse;
    cmd_msg_t    cmd;
    marker_msg_t marker;
    ctl_msg_t    ctl;
} recv_msg_t;


static int accept_command(const cmd_msg_t *command, uint64_t t)
{
    pthread_mutex_lock(&g_state_mutex);
    uint64_t accepted_at = now_ns();
    enforce_stale_locked(accepted_at);
    if (atomic_load(&g_tick_error) || !command->t_send_ns ||
        command->t_send_ns > t || accepted_at - command->t_send_ns >= STALE_NS) {
        pthread_mutex_unlock(&g_state_mutex);
        return 1;
    }

    g_last_cmd = t;

    log_ev(t, EV_CMD_RX, command->seq, 0);

    if (g_state == MOTOR_STOPPED) {

        if (++g_fresh >= RESUME_AFTER) {
            g_state = MOTOR_RUNNING;
            g_speed = command->speed_mm_s;

            log_ev(now_ns(), EV_RESUME, 0, 0);
        }

    } else {
        g_speed = command->speed_mm_s;
    }

    pthread_mutex_unlock(&g_state_mutex);
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 1 && argc != 3)
        return 2;
    if (argc == 3) {
        int pid = supervision_parse_id(argv[1]);
        int chid = supervision_parse_id(argv[2]);
        if (pid < 1 || chid < 0)
            return 2;
        g_supervisor = ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, 0);
        if (g_supervisor == -1)
            return 1;
    }
    if (configure_fifo("motor", MOTOR_PRIO) != 0)
        return 1;

    name_attach_t *att = name_attach(NULL, MOTOR_NAME, 0);

    if (!att) {
        perror("motor: name_attach");
        return 1;
    }

    printf("motor watchdog: stale timeout %d ms\n",
           STALE_TIMEOUT_MS);
    fflush(stdout);

    int running = 1;
    int failed = 0;
    uint64_t main_deadline = 0;

    atomic_store(&g_tick_running, 1);

    int tick_rc = create_tick();

    if (tick_rc != 0) {
        fprintf(stderr,
                "motor: tick thread failed: %d\n", tick_rc);

        name_detach(att, 0);
        return 1;
    }

    g_tick_started = 1;

    int tick_policy = 0;
    struct sched_param tick_priority = {0};
    tick_rc = pthread_getschedparam(g_tick_thread, &tick_policy, &tick_priority);
    if (tick_rc != 0 || tick_policy != SCHED_FIFO ||
        tick_priority.sched_priority != WATCHDOG_PRIO) {
        fprintf(stderr, "motor: watchdog scheduling verification failed (status=%d policy=%d priority=%d)\n",
                tick_rc, tick_policy, tick_priority.sched_priority);
        stop_tick();
        name_detach(att, 0);
        return 1;
    }
    printf("motor watchdog scheduling: FIFO priority=%d\n", tick_priority.sched_priority);
    printf("motor watchdog timer: pulse id=%d\n", g_tick_timer);
    printf("motor dual clock: cycles_per_sec=%llu\n", (unsigned long long)cycle_frequency());
    fflush(stdout);

    while (running) {

        /*
         * MsgReceive leaves the thread at the last sender's priority, including nav's.
         * Timeout wakes must run at the motor's own priority, so restore it every pass.
         */
        if (pthread_setschedprio(pthread_self(), MOTOR_PRIO) != 0) {
            perror("motor: restore main priority");
            failed = 1;
            break;
        }

        uint64_t wait = STALE_NS;
        pthread_mutex_lock(&g_state_mutex);
        uint64_t now = now_ns();

        /* Reaching the loop top after the previous pass's deadline is main-loop lateness (R2). */
        if (main_deadline && now > main_deadline)
            log_ev(now, EV_MAIN_LATE, 0, now - main_deadline);
        enforce_stale_locked(now);

        if (g_state == MOTOR_RUNNING) {
            wait = STALE_NS - (now - g_last_cmd);
        }

        pthread_mutex_unlock(&g_state_mutex);

        if (wait < 1000)
            wait = 1000;

        /* Absolute receive deadline: a timeout wake later than this measures main-loop starvation. */
        main_deadline = now_ns() + wait;

        if (TimerTimeout(
            CLOCK_MONOTONIC,
            _NTO_TIMEOUT_RECEIVE,
            NULL,
            &wait,
            NULL
        ) == -1) {
            perror("motor: TimerTimeout");
            failed = 1;
            break;
        }

        recv_msg_t m;

        rcvid_t rcvid = MsgReceive(
            att->chid, &m, sizeof m, NULL
        );

        if (rcvid == -1) {
            if (errno == ETIMEDOUT || errno == EINTR)
                continue;

            perror("motor: MsgReceive");
            failed = 1;
            break;
        }

        uint64_t t = now_ns();
        if (rcvid == 0) {
            if (m.pulse.code == _PULSE_CODE_DISCONNECT)
                ConnectDetach(m.pulse.scoid);

            continue;
        }

        reply_t rep = {0, 0};

        switch (m.type) {

        case MSG_CMD:
            rep.status = accept_command(&m.cmd, t);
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
        case MSG_SHUTDOWN: {
            if (m.type == MSG_SHUTDOWN) {
                stop_tick();
                running = 0;
            }
            int count = dump_log();
            if (count < 0)
                rep.status = 1;
            else
                rep.value = (uint32_t)count;
            MsgReply(rcvid, EOK, &rep, sizeof rep);
            break;
        }

        default:
            rep.status = 1;

            MsgReply(rcvid, EOK, &rep, sizeof rep);
            break;
        }
    }

    stop_tick();

    name_detach(att, 0);
    return failed || atomic_load(&g_tick_error) ? 1 : 0;
}
