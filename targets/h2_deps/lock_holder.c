/* lock_holder.c - shared-lock dependency: owns a process-shared mutex in shared memory and uses it briefly every 10 ms.
 * Fault: SIGUSR1 makes it take the lock and never give it back (a lock held by a hung owner), so a client's
 * pthread_mutex_lock() never returns. */
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <unistd.h>
#include <sys/mman.h>
#include "h2_common.h"

typedef struct { pthread_mutex_t lock; uint64_t value; } h2_shared_t;
static volatile sig_atomic_t hold_forever;

static void on_usr1(int sig) { (void)sig; hold_forever = 1; }

int main(void)
{
    if (h2_priority("lock_holder", H2_DEP_PRIORITY) != 0) return 1;
    (void)shm_unlink(H2_LOCK_SHM);
    const int fd = shm_open(H2_LOCK_SHM, O_RDWR | O_CREAT | O_EXCL, 0600);
    if (fd == -1) { perror("lock_holder: shm_open"); return 1; }
    if (ftruncate(fd, sizeof(h2_shared_t)) == -1) { perror("lock_holder: ftruncate"); close(fd); return 1; }
    h2_shared_t *s = mmap(NULL, sizeof *s, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (s == MAP_FAILED) { perror("lock_holder: mmap"); return 1; }
    pthread_mutexattr_t a;
    if (pthread_mutexattr_init(&a) != 0 || pthread_mutexattr_setpshared(&a, PTHREAD_PROCESS_SHARED) != 0 ||
        pthread_mutex_init(&s->lock, &a) != 0) { fprintf(stderr, "lock_holder: mutex setup failed\n"); return 1; }
    struct sigaction sa = { .sa_handler = on_usr1 };
    if (sigemptyset(&sa.sa_mask) == -1 || sigaction(SIGUSR1, &sa, NULL) == -1) { perror("lock_holder: sigaction"); return 1; }
    const int chid = h2_periodic(H2_PERIOD_NS, H2_DEP_PRIORITY);
    if (chid == -1) { perror("lock_holder: timer"); return 1; }
    printf("LOCK_READY\n");
    fflush(stdout);
    struct _pulse pulse;
    for (;;) {
        if (hold_forever) {
            if (pthread_mutex_lock(&s->lock) != 0) { fprintf(stderr, "lock_holder: lock failed\n"); return 1; }
            printf("LOCK_HELD_FOREVER\n");
            fflush(stdout);
            for (;;) pause();
        }
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) == -1) continue;   /* EINTR on SIGUSR1 */
        if (pthread_mutex_lock(&s->lock) != 0) continue;
        ++s->value;
        if (pthread_mutex_unlock(&s->lock) != 0) fprintf(stderr, "lock_holder: unlock failed\n");
    }
}
