/* guard_inversion.c - heater guard that reads the beat under a mutex it shares with a low-priority logger (locker.c).
 * It is heater_guard.c (fixed 5 ms poll) plus that lock. MUTEX_PROTOCOL chooses the lock's protocol:
 *   planted bug: PTHREAD_PRIO_NONE    - a low-priority holder preempted by medium load blocks the guard (priority inversion)
 *   candidate:   PTHREAD_PRIO_INHERIT - the holder inherits the guard's priority while the guard waits, and lets go. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include <pthread.h>
#include <sched.h>
#include <time.h>
#include <stdint.h>
#include <sys/mman.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>
#include "chaoslab_probe.h"
#include "h2_common.h"

#ifndef MUTEX_PROTOCOL
#error "MUTEX_PROTOCOL must be PTHREAD_PRIO_NONE or PTHREAD_PRIO_INHERIT"
#endif
#define POLL_MS 5
#define STALE_POLLS 5
#ifndef H2_SHMEM_FILES
#error "the inversion guard keeps its files off the disk: build with -DH2_SHMEM_FILES"
#endif

typedef struct { pthread_mutex_t lock; uint64_t logged; } h2_inv_t;   /* layout shared with locker.c */

static void heater_off(void)
{
    int fd = open(H2_SAFE_FILE, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd >= 0) {
        if (write(fd, "HEATER_OFF\n", 11) != 11) perror("guard: safe file");
        close(fd);
    }
}

int main(void)
{
    if (h2_priority("guard", 58) != 0) return 1;
    (void)shm_unlink(H2_INV_SHM);
    const int sfd = shm_open(H2_INV_SHM, O_RDWR | O_CREAT | O_EXCL, 0600);
    if (sfd == -1 || ftruncate(sfd, sizeof(h2_inv_t)) == -1) { perror("guard: shm"); return 1; }
    h2_inv_t *s = mmap(NULL, sizeof *s, PROT_READ | PROT_WRITE, MAP_SHARED, sfd, 0);
    close(sfd);
    if (s == MAP_FAILED) { perror("guard: mmap"); return 1; }
    pthread_mutexattr_t a;
    if (pthread_mutexattr_init(&a) != 0 || pthread_mutexattr_setpshared(&a, PTHREAD_PROCESS_SHARED) != 0 ||
        pthread_mutexattr_setprotocol(&a, MUTEX_PROTOCOL) != 0 || pthread_mutex_init(&s->lock, &a) != 0) {
        fprintf(stderr, "guard: mutex setup failed\n");
        return 1;
    }
    const int fd = open(H2_BEAT_FILE, O_RDONLY);
    const int chid = h2_periodic(POLL_MS * 1000000L, 58);
    if (fd < 0 || chid < 0) { perror("guard: setup"); return 1; }
    printf("GUARD_READY\n");
    fflush(stdout);
    char last[32] = "", now[32];
    int stale = 0, tripped = 0;
    struct _pulse pulse;
    for (;;) {
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) < 0) continue;
        if (pthread_mutex_lock(&s->lock) != 0) continue;
        ssize_t n = pread(fd, now, sizeof now - 1, 0);
        if (pthread_mutex_unlock(&s->lock) != 0) perror("guard: unlock");
        if (n < 0) n = 0;
        now[n] = 0;
        if (n > 0 && strcmp(now, last) != 0) { strcpy(last, now); stale = 0; continue; }
        if (++stale >= STALE_POLLS && !tripped) {
            tripped = 1;
            heater_off();
            chaoslab_probe_safe_state();
            printf("HEATER_OFF\n");
            fflush(stdout);
        }
    }
}
