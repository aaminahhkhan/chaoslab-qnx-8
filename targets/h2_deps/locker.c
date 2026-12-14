/* locker.c - low-priority logger that shares the guard's mutex (guard_inversion.c). Every 4 ms it takes the lock and
 * works for 3 ms under it, so it holds the lock about three quarters of the time. Priority 20: below the medium load. */
#include <fcntl.h>
#include <stdint.h>
#include <unistd.h>
#include <sys/mman.h>
#include "h2_common.h"

#define LOCKER_PRIORITY 20
typedef struct { pthread_mutex_t lock; uint64_t logged; } h2_inv_t;

static uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ull + (uint64_t)ts.tv_nsec;
}

int main(void)
{
    if (h2_priority("locker", LOCKER_PRIORITY) != 0) return 1;
    const int fd = shm_open(H2_INV_SHM, O_RDWR, 0);
    if (fd == -1) { perror("locker: shm_open"); return 1; }
    h2_inv_t *s = mmap(NULL, sizeof *s, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (s == MAP_FAILED) { perror("locker: mmap"); return 1; }
    const int chid = h2_periodic(4000000L, LOCKER_PRIORITY);
    if (chid == -1) { perror("locker: timer"); return 1; }
    printf("LOCKER_READY\n");
    fflush(stdout);
    struct _pulse pulse;
    for (;;) {
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) == -1) continue;
        if (pthread_mutex_lock(&s->lock) != 0) continue;
        const uint64_t until = now_ns() + 3000000ull;
        while (now_ns() < until) ++s->logged;
        if (pthread_mutex_unlock(&s->lock) != 0) fprintf(stderr, "locker: unlock failed\n");
    }
}
