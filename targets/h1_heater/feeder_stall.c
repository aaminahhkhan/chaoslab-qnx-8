/* feeder.c - temperature feeder for a small heater controller.
 * Writes an increasing beat counter to a file every 10 ms so the guard can tell the feeder is alive. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <time.h>
#include <pthread.h>
#include <sched.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>
#include <stdint.h>
#include <sys/syspage.h>

#define BEAT_FILE "/tmp/h1_beat"
#define PERIOD_NS 10000000L
#define STALL_LOG_MS 10.0   /* diagnostic copy: log every beat write that takes longer than this */

int main(void)
{
    /* Above the heaviest load profile (49): a starved feeder would be a false alarm, not a fault to test. */
    struct sched_param prio = { .sched_priority = 52 };
    if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &prio) != 0) { perror("feeder: priority"); return 1; }
    int fd = open(BEAT_FILE, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    int chid = ChannelCreate(0);
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, SIGEV_PULSE_PRIO_INHERIT, 1, 0);
    timer_t timer;
    if (fd < 0 || chid < 0 || coid < 0 || timer_create(CLOCK_MONOTONIC, &ev, &timer) < 0) {
        perror("feeder: setup");
        return 1;
    }
    struct itimerspec every = { .it_value = { 0, PERIOD_NS }, .it_interval = { 0, PERIOD_NS } };
    if (timer_settime(timer, 0, &every, NULL) < 0) { perror("feeder: timer"); return 1; }
    unsigned long beat = 0;
    struct _pulse pulse;
    for (;;) {
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) < 0) continue;
        char text[32];
        int n = snprintf(text, sizeof text, "%020lu\n", ++beat);
        const uint64_t before = ClockCycles();
        if (pwrite(fd, text, (size_t)n, 0) != n) { perror("feeder: write"); return 1; }
        const double took_ms = (double)(ClockCycles() - before) / ((double)SYSPAGE_ENTRY(qtime)->cycles_per_sec / 1000.0);
        if (took_ms > STALL_LOG_MS) { printf("WRITE_STALL beat=%lu ms=%.3f\n", beat, took_ms); fflush(stdout); }
        if (beat == 1) { printf("FEEDER_READY\n"); fflush(stdout); }
    }
}
