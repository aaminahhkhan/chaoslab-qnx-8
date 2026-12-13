/* Diagnostic probe (no verdict): does writing the heater feeder's beat file to /tmp ever stall for a long time on this machine?
 * Same pattern as targets/h1_heater/feeder.c: priority 52, pulse timer every 10 ms, pwrite of a counter at offset 0.
 * Reports the longest write, the longest gap between two writes, and how many gaps exceed 25 ms (the guard's trip time). */
#include <errno.h>
#include <fcntl.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>
#include <sys/syspage.h>

#define PERIOD_NS 10000000L
#define TRIP_MS 25.0

int main(int argc, char **argv)
{
    char *end = NULL;
    if (argc != 3) { fprintf(stderr, "usage: beat_write_probe FILE SECONDS\n"); return 2; }
    errno = 0;
    long seconds = strtol(argv[2], &end, 10);
    if (errno != 0 || *end != '\0' || seconds < 1 || seconds > 3600) { fprintf(stderr, "bad seconds\n"); return 2; }
    const double per_ms = (double)SYSPAGE_ENTRY(qtime)->cycles_per_sec / 1000.0;
    struct sched_param prio = { .sched_priority = 52 };
    if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &prio) != 0) { perror("probe: priority"); return 1; }
    int fd = open(argv[1], O_WRONLY | O_CREAT | O_TRUNC, 0644);
    int chid = ChannelCreate(0);
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, SIGEV_PULSE_PRIO_INHERIT, 1, 0);
    timer_t timer;
    if (fd < 0 || chid < 0 || coid < 0 || timer_create(CLOCK_MONOTONIC, &ev, &timer) < 0) { perror("probe: setup"); return 1; }
    struct itimerspec every = { .it_value = { 0, PERIOD_NS }, .it_interval = { 0, PERIOD_NS } };
    if (timer_settime(timer, 0, &every, NULL) < 0) { perror("probe: timer"); return 1; }
    const long total = seconds * 100;
    double max_write = 0, max_gap = 0;
    long over = 0, n = 0;
    uint64_t prev = 0;
    struct _pulse pulse;
    while (n < total) {
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) < 0) continue;
        char text[32];
        int len = snprintf(text, sizeof text, "%020ld\n", ++n);
        uint64_t a = ClockCycles();
        ssize_t w = pwrite(fd, text, (size_t)len, 0);
        uint64_t b = ClockCycles();
        if (w != len) { perror("probe: write"); return 1; }
        double wr = (double)(b - a) / per_ms;
        if (wr > max_write) max_write = wr;
        if (prev != 0) {
            double gap = (double)(a - prev) / per_ms;
            if (gap > max_gap) max_gap = gap;
            if (gap > TRIP_MS) over++;
        }
        prev = a;
    }
    printf("writes=%ld max_write_ms=%.3f max_gap_ms=%.3f gaps_over_%.0f_ms=%ld (cycle-counter ms)\n", n, max_write, max_gap, TRIP_MS, over);
    return 0;
}
