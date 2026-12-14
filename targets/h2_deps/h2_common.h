/* h2_common.h - shared pieces of the dependency-fault targets.
 * The guard is the unchanged heater guard (../h1_heater/heater_guard.c): it watches the beat file and switches the
 * heater off when the beat goes stale. Here the feeder can only beat after it got a value from a DEPENDENCY (a message
 * server, a resource manager, a shared lock or fresh memory), and the fault is applied to that dependency. */
#ifndef H2_COMMON_H
#define H2_COMMON_H
#include <stdio.h>
#include <time.h>
#include <pthread.h>
#include <sched.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>

#ifdef H2_SHMEM_FILES
/* Beat and safe-state files in /dev/shmem, served by the process manager at the caller's priority. /tmp on the guest is
 * a disk file system whose driver threads run at priorities 10 and 21, so load on every CPU can delay any file I/O there. */
#define H2_BEAT_FILE "/dev/shmem/h2_beat"
#define H2_SAFE_FILE "/dev/shmem/h2_safe"
#else
#define H2_BEAT_FILE "/tmp/h1_beat"      /* the file the unchanged heater guard reads */
#define H2_SAFE_FILE "/tmp/h1_safe"
#endif
#define H2_PERIOD_NS 10000000L           /* 10 ms beat, as in the heater feeder */
#define H2_FEEDER_PRIORITY 52            /* as in the heater feeder: above every ordinary load (at most 49) */
#define H2_DEP_PRIORITY 50               /* dependencies also sit above the ordinary load, below the feeder */
#define H2_SERVER_NAME "h2_sensor"
#define H2_RM_PATH "/dev/h2_sensor"
#define H2_LOCK_SHM "/h2_lock"
#define H2_INV_SHM "/h2_inversion"

static inline int h2_priority(const char *who, int priority)
{
    struct sched_param p = { .sched_priority = priority };
    const int rc = pthread_setschedparam(pthread_self(), SCHED_FIFO, &p);
    if (rc != 0) { fprintf(stderr, "%s: priority %d refused (code %d)\n", who, priority, rc); return -1; }
    return 0;
}

/* A periodic pulse timer on a private channel, its pulse at an EXPLICIT priority; returns the channel id, or -1.
 * Not the inherit-priority pulse flag: on the QNX 8.0 guest a timer pulse created that way stalled for the whole of a 1 s load
 * whenever two busy loads at priority 10 or more filled both vCPUs, even for a thread at 58; with an explicit priority the
 * worst gap was 6 ms (evidence/h2_deps/timer_pulse_priority.txt). */
static inline int h2_periodic(long period_ns, int pulse_priority)
{
    const int chid = ChannelCreate(_NTO_CHF_PRIVATE);
    if (chid == -1) return -1;
    const int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1) return -1;
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, pulse_priority, 1, 0);
    timer_t timer;
    if (timer_create(CLOCK_MONOTONIC, &ev, &timer) == -1) return -1;
    struct itimerspec every = { .it_value = { 0, period_ns }, .it_interval = { 0, period_ns } };
    if (timer_settime(timer, 0, &every, NULL) == -1) return -1;
    return chid;
}
#endif
