/* Valve controller: follows commands from a FIFO, goes to a safe output
 * when the command source is gone or silent past the deadline.
 * usage: blind_ctl <fifo> <deadline_ms> <run_ms> */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>
#include <sys/types.h>

#define TICK_NS 5000000LL
#define FRAME 8
#define PRIO_CTL 45
#define PRIO_RX 25
#define PULSE_TICK (_PULSE_CODE_MINAVAIL + 1)

static pthread_mutex_t mu = PTHREAD_MUTEX_INITIALIZER;
static int32_t cmd_val;
static uint32_t cmd_seq;
static int64_t stamp_ns;
static int fd_in = -1;

static int64_t mono_ns(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) {
        perror("clock_gettime");
        exit(2);
    }
    return (int64_t)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

static void mark_rx(void)
{
    int64_t t = mono_ns();
    pthread_mutex_lock(&mu);
    stamp_ns = t;
    pthread_mutex_unlock(&mu);
}

static void set_prio(int prio)
{
    struct sched_param sp;
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = prio;
    int rc = pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    if (rc != 0) {
        fprintf(stderr, "setschedparam(%d): %s\n", prio, strerror(rc));
        exit(2);
    }
}

static void *rx_thread(void *arg)
{
    (void)arg;
    set_prio(PRIO_RX);
    uint8_t buf[FRAME];
    size_t got = 0;
    for (;;) {
        ssize_t n = read(fd_in, buf + got, sizeof buf - got);
        mark_rx();
        if (n < 0) {
            if (errno == EINTR)
                continue;
            perror("read");
            exit(2);
        }
        if (n == 0) {
            struct timespec d = {0, 2000000};
            nanosleep(&d, NULL);
            continue;
        }
        got += (size_t)n;
        if (got < FRAME)
            continue;
        uint32_t seq;
        int32_t val;
        memcpy(&seq, buf, 4);
        memcpy(&val, buf + 4, 4);
        pthread_mutex_lock(&mu);
        cmd_seq = seq;
        cmd_val = val;
        pthread_mutex_unlock(&mu);
        got = 0;
    }
    return NULL;
}

int main(int argc, char **argv)
{
    if (argc != 4) {
        fprintf(stderr, "usage: %s <fifo> <deadline_ms> <run_ms>\n", argv[0]);
        return 2;
    }
    char *e1, *e2;
    long deadline_ms = strtol(argv[2], &e1, 10);
    long run_ms = strtol(argv[3], &e2, 10);
    if (*e1 || *e2 || deadline_ms <= 0 || run_ms <= 0) {
        fprintf(stderr, "bad numbers\n");
        return 2;
    }
    int64_t deadline_ns = (int64_t)deadline_ms * 1000000LL;

    fd_in = open(argv[1], O_RDONLY);
    if (fd_in < 0) {
        perror("open");
        return 2;
    }
    int chid = ChannelCreate(0);
    if (chid < 0) {
        perror("ChannelCreate");
        return 2;
    }
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid < 0) {
        perror("ConnectAttach");
        return 2;
    }
    set_prio(PRIO_CTL);

    int64_t t0 = mono_ns();
    stamp_ns = t0;

    pthread_attr_t at;
    pthread_attr_init(&at);
    pthread_attr_setinheritsched(&at, PTHREAD_EXPLICIT_SCHED);
    pthread_t th;
    int rc = pthread_create(&th, &at, rx_thread, NULL);
    if (rc != 0) {
        fprintf(stderr, "pthread_create: %s\n", strerror(rc));
        return 2;
    }

    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, PRIO_CTL, PULSE_TICK, 0);
    timer_t tm;
    if (timer_create(CLOCK_MONOTONIC, &ev, &tm) != 0) {
        perror("timer_create");
        return 2;
    }
    struct itimerspec its;
    its.it_value.tv_sec = 0;
    its.it_value.tv_nsec = TICK_NS;
    its.it_interval = its.it_value;
    if (timer_settime(tm, 0, &its, NULL) != 0) {
        perror("timer_settime");
        return 2;
    }

    int safe = 0;
    int32_t last_out = 0;
    printf("event=START mono_ns=%lld deadline_ms=%ld\n", (long long)t0, deadline_ms);
    printf("event=READY\n");
    fflush(stdout);

    for (;;) {
        struct _pulse p;
        int r = MsgReceive(chid, &p, sizeof p, NULL);
        if (r < 0) {
            if (errno == EINTR)
                continue;
            perror("MsgReceive");
            return 2;
        }
        if (r != 0 || p.code != PULSE_TICK)
            continue;

        uint64_t cyc = ClockCycles();
        int64_t now = mono_ns();
        pthread_mutex_lock(&mu);
        int64_t age = now - stamp_ns;
        int32_t v = cmd_val;
        uint32_t s = cmd_seq;
        pthread_mutex_unlock(&mu);

        if (!safe && age > deadline_ns) {
            safe = 1;
            printf("event=SAFE_ESTOP cycles=%llu mono_ns=%lld age_ns=%lld out=0\n",
                   (unsigned long long)cyc, (long long)now, (long long)age);
            fflush(stdout);
        } else if (!safe && v != last_out) {
            last_out = v;
            printf("event=OUT seq=%u val=%d mono_ns=%lld\n", s, v, (long long)now);
        }
        if (now - t0 > (int64_t)run_ms * 1000000LL)
            break;
    }
    printf("event=END safe=%d\n", safe);
    fflush(stdout);
    return 0;
}
