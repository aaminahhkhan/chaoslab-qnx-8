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

#define BEAT_FILE "/dev/shmem/h1_beat"
#define PERIOD_NS 10000000L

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
        if (pwrite(fd, text, (size_t)n, 0) != n) { perror("feeder: write"); return 1; }
        if (beat == 1) { printf("FEEDER_READY\n"); fflush(stdout); }
    }
}
