/* heater_guard_exit.c - copy of heater_guard.c for the level-0 process_exit check: after it trips it ends its own process, and that end is the observable safe-state change.
 * Original description: switches the heater off when the temperature feeder goes quiet.
 * Polls the feeder's beat counter every POLL_MS; STALE_POLLS polls (25 ms at the fixed 5 ms rate, against a 10 ms feeder period) in a row without a new beat means the feeder is dead
 * or hung, so the heater is switched off (here: /tmp/h1_safe is written) and the guard reports it once.
 * Build flags choose the reaction speed: the fixed build polls every 5 ms, the buggy build every 40 ms. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <pthread.h>
#include <sched.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>
#ifndef NO_PROBE
#include "chaoslab_probe.h"
#endif

#ifndef POLL_MS
#define POLL_MS 5
#endif
#define STALE_POLLS 5
#define BEAT_FILE "/tmp/h1_beat"
#define SAFE_FILE "/tmp/h1_safe"

static void heater_off(void)
{
    int fd = open(SAFE_FILE, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd >= 0) {
        if (write(fd, "HEATER_OFF\n", 11) != 11) perror("guard: safe file");
        close(fd);
    }
}

int main(void)
{
    struct sched_param prio = { .sched_priority = 58 };
    if (pthread_setschedparam(pthread_self(), SCHED_FIFO, &prio) != 0) { perror("guard: priority"); return 1; }
    int fd = open(BEAT_FILE, O_RDONLY);
    int chid = ChannelCreate(0);
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, SIGEV_PULSE_PRIO_INHERIT, 1, 0);
    timer_t timer;
    if (fd < 0 || chid < 0 || coid < 0 || timer_create(CLOCK_MONOTONIC, &ev, &timer) < 0) {
        perror("guard: setup");
        return 1;
    }
    struct itimerspec every = { .it_value = { 0, POLL_MS * 1000000L }, .it_interval = { 0, POLL_MS * 1000000L } };
    if (timer_settime(timer, 0, &every, NULL) < 0) { perror("guard: timer"); return 1; }
    printf("GUARD_READY\n");
    fflush(stdout);
    char last[32] = "", now[32];
    int stale = 0, tripped = 0;
    struct _pulse pulse;
    for (;;) {
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) < 0) continue;
        ssize_t n = pread(fd, now, sizeof now - 1, 0);
        if (n < 0) n = 0;
        now[n] = 0;
        if (n > 0 && strcmp(now, last) != 0) { strcpy(last, now); stale = 0; continue; }
        if (++stale >= STALE_POLLS && !tripped) {
            tripped = 1;
            heater_off();
#ifndef NO_PROBE
            chaoslab_probe_safe_state();
#endif
            printf("HEATER_OFF\n");
            fflush(stdout);
            return 0;    /* level-0 variant: the end of this process is the observable safe-state change */
        }
    }
}
