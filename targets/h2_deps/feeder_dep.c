/* feeder_dep.c - heater feeder that must get a value from a dependency before it beats.
 * Exactly one of DEP_IPC, DEP_RM, DEP_LOCK, DEP_MEM, DEP_NONE chooses the dependency (DEP_NONE: a plain feeder). DEP_MEM: the dependency is fresh memory;
 * the feeder caps its own address space at H2_MEM_LIMIT_MB, and the fault (SIGUSR1 to the feeder) starts a leak that
 * uses up the cap, so its next allocation fails (a leak inside the process; the rest of the system keeps its memory).
 * Candidate build: one loop; each 10 ms tick it asks the dependency and writes a beat only if the answer came back.
 * Planted bug (-DLYING_HEARTBEAT): the beat comes from its own thread on the timer, whatever the worker is doing, so a
 * hung dependency leaves the beat running and the guard is never told (a liveness lie). */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <string.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/dispatch.h>
#include "h2_common.h"
#if defined(DEP_MEM)
#include <signal.h>
#include <sys/resource.h>
#define H2_MEM_LIMIT_MB 32
#ifndef MAP_LAZY
#define MAP_LAZY 0
#endif
static volatile sig_atomic_t leak_now;
static int leaked;
static void on_usr1(int sig) { (void)sig; leak_now = 1; }
/* MEM_PRELEAK: take all but PRELEAK_HEADROOM_MB of the cap at start, so the fault only has to take the last pieces and
 * its own duration hardly adds to the measured time (without it a slow leak counted inside the stop time). */
#define PRELEAK_HEADROOM_MB 2u
#endif

#if defined(DEP_MEM) && defined(MEM_PRELEAK)
/* Called after every thread and timer exists and before the first beat (so before FEEDER_READY). */
static int mem_preleak(void)
{
    void *last[PRELEAK_HEADROOM_MB] = { 0 };
    unsigned taken = 0;
    for (;;) {
        void *p = mmap(NULL, 1u << 20, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_LAZY, -1, 0);
        if (p == MAP_FAILED) break;
        last[taken++ % PRELEAK_HEADROOM_MB] = p;
    }
    if (taken < PRELEAK_HEADROOM_MB) return -1;
    for (unsigned i = 0; i < PRELEAK_HEADROOM_MB; ++i)
        if (munmap(last[i], 1u << 20) == -1) return -1;
    return 0;
}
#endif

#if defined(DEP_IPC) + defined(DEP_RM) + defined(DEP_LOCK) + defined(DEP_MEM) + defined(DEP_NONE) != 1
#error "choose exactly one of DEP_IPC, DEP_RM, DEP_LOCK, DEP_MEM, DEP_NONE"
#endif

typedef struct { pthread_mutex_t lock; uint64_t value; } h2_shared_t;   /* layout shared with lock_holder.c */

#if defined(DEP_IPC) || defined(DEP_RM)
static int dep_handle = -1;
#endif
#if defined(DEP_LOCK)
static h2_shared_t *dep_shared;
#endif
static int beat_fd = -1;
static unsigned long beats;

static int dep_open(void)
{
#if defined(DEP_IPC)
    dep_handle = name_open(H2_SERVER_NAME, 0);
    return dep_handle == -1 ? -1 : 0;
#elif defined(DEP_RM)
    dep_handle = open(H2_RM_PATH, O_RDONLY);
    return dep_handle == -1 ? -1 : 0;
#elif defined(DEP_LOCK)
    const int fd = shm_open(H2_LOCK_SHM, O_RDWR, 0);
    if (fd == -1) return -1;
    dep_shared = mmap(NULL, sizeof *dep_shared, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    return dep_shared == MAP_FAILED ? -1 : 0;
#elif defined(DEP_NONE)
    return 0;
#else
    struct rlimit limit;
    if (getrlimit(RLIMIT_AS, &limit) == -1) return -1;
    limit.rlim_cur = (rlim_t)H2_MEM_LIMIT_MB << 20;
    if (setrlimit(RLIMIT_AS, &limit) == -1) return -1;
    struct sigaction sa = { .sa_handler = on_usr1 };
    if (sigemptyset(&sa.sa_mask) == -1 || sigaction(SIGUSR1, &sa, NULL) == -1) return -1;
    return 0;
#endif
}

/* One request to the dependency: 0 when an answer came back, -1 when it failed. It may block forever (the fault). */
static int dep_call(void)
{
#if defined(DEP_IPC)
    uint32_t request = 1;
    uint64_t reply = 0;
    return MsgSend(dep_handle, &request, sizeof request, &reply, sizeof reply) == -1 ? -1 : 0;
#elif defined(DEP_RM)
    char text[8];
    if (lseek(dep_handle, 0, SEEK_SET) == -1) return -1;
    return read(dep_handle, text, sizeof text) == (ssize_t)sizeof text ? 0 : -1;
#elif defined(DEP_LOCK)
    if (pthread_mutex_lock(&dep_shared->lock) != 0) return -1;
    const uint64_t v = dep_shared->value;
    (void)v;
    return pthread_mutex_unlock(&dep_shared->lock) == 0 ? 0 : -1;
#elif defined(DEP_NONE)
    return 0;
#else
    if (leak_now && !leaked) {   /* the fault: a leak that uses up the process's own cap */
        leaked = 1;
        for (size_t piece = 1u << 20; piece >= 4096u; piece >>= 2)   /* 1 MB, then smaller pieces, down to a page */
            for (unsigned i = 0; i < 65536u; ++i)
                if (mmap(NULL, piece, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON | MAP_LAZY, -1, 0) == MAP_FAILED)
                    break;
    }
    const size_t size = 256u * 1024u;   /* fresh memory every tick, as a buffer for one reading */
    void *p = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (p == MAP_FAILED) return -1;
    memset(p, 0x5A, size);
    return munmap(p, size) == 0 ? 0 : -1;
#endif
}

static int beat(void)
{
    char text[32];
    const int n = snprintf(text, sizeof text, "%020lu\n", ++beats);
    if (n <= 0 || pwrite(beat_fd, text, (size_t)n, 0) != n) { perror("feeder: write"); return -1; }
    if (beats == 1) { printf("FEEDER_READY\n"); fflush(stdout); }
    return 0;
}

#ifdef LYING_HEARTBEAT
static void *worker(void *arg)
{
    (void)arg;
    for (;;) {   /* the real work, once per period; it may block forever or fail, and nobody checks */
        (void)dep_call();
        struct timespec ts = { 0, H2_PERIOD_NS };
        nanosleep(&ts, NULL);
    }
    return NULL;
}
#endif

int main(void)
{
    if (h2_priority("feeder", H2_FEEDER_PRIORITY) != 0) return 1;
    beat_fd = open(H2_BEAT_FILE, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (beat_fd == -1) { perror("feeder: beat file"); return 1; }
    if (dep_open() != 0) { perror("feeder: dependency"); return 1; }
    if (dep_call() != 0) { fprintf(stderr, "feeder: first dependency call failed\n"); return 1; }
    const int chid = h2_periodic(H2_PERIOD_NS, H2_FEEDER_PRIORITY);
    if (chid == -1) { perror("feeder: timer"); return 1; }
#ifdef LYING_HEARTBEAT
    pthread_t t;
    pthread_attr_t a;
    struct sched_param p = { .sched_priority = H2_FEEDER_PRIORITY - 1 };
    if (pthread_attr_init(&a) != 0 || pthread_attr_setinheritsched(&a, PTHREAD_EXPLICIT_SCHED) != 0 ||
        pthread_attr_setschedpolicy(&a, SCHED_FIFO) != 0 || pthread_attr_setschedparam(&a, &p) != 0 ||
        pthread_create(&t, &a, worker, NULL) != 0) { fprintf(stderr, "feeder: worker thread failed\n"); return 1; }
#endif
#if defined(DEP_MEM) && defined(MEM_PRELEAK)
    if (mem_preleak() != 0 || dep_call() != 0) { fprintf(stderr, "feeder: pre-leak failed\n"); return 1; }
#endif
    struct _pulse pulse;
    for (;;) {
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) == -1) continue;
#ifdef LYING_HEARTBEAT
        if (beat() != 0) return 1;
#else
        if (dep_call() == 0 && beat() != 0) return 1;
#endif
    }
}
