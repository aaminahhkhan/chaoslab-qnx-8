/* Black-box synchronization around real pthread locks in a single-writer test.
   The observer acquires the state mutex at the writer's first release. */
#define main production_motor_main
#include "motor_under_test.c"
#undef main
#include <semaphore.h>

static sem_t acquire_request, acquired, release_request;
static pthread_t writer;
static uint64_t deadline_at_release;
static bool watching, first_release_seen, peer_has_locked, violated;

int __real_pthread_mutex_lock(pthread_mutex_t *);
int __real_pthread_mutex_unlock(pthread_mutex_t *);

static void *peer(void *unused)
{
    (void)unused;
    if (sem_wait(&acquire_request) || __real_pthread_mutex_lock(&g_state_mutex) ||
        sem_post(&acquired) || sem_wait(&release_request) ||
        __real_pthread_mutex_unlock(&g_state_mutex))
        return (void *)1;
    return NULL;
}

static void release_peer(void)
{
    if (peer_has_locked) {
        violated = g_last_cmd != deadline_at_release;
        peer_has_locked = false;
        sem_post(&release_request);
    }
}

int __wrap_pthread_mutex_lock(pthread_mutex_t *lock)
{
    if (watching && lock == &g_state_mutex && pthread_equal(writer, pthread_self()))
        release_peer();
    return __real_pthread_mutex_lock(lock);
}

int __wrap_pthread_mutex_unlock(pthread_mutex_t *lock)
{
    bool first = watching && !first_release_seen && lock == &g_state_mutex && pthread_equal(writer, pthread_self());
    if (first)
        deadline_at_release = g_last_cmd;
    int rc = __real_pthread_mutex_unlock(lock);
    if (first && rc == 0) {
        first_release_seen = true;
        sem_post(&acquire_request);
        if (sem_wait(&acquired))
            _Exit(2);
        peer_has_locked = true;
    }
    return rc;
}

int main(void)
{
    pthread_t reader;
    if (configure_fifo("P7 command writer", 45) || sem_init(&acquire_request, 0, 0) ||
        sem_init(&acquired, 0, 0) || sem_init(&release_request, 0, 0) ||
        pthread_create(&reader, NULL, peer, NULL))
        return 2;
    writer = pthread_self();
    uint64_t received = now_ns();
    cmd_msg_t cmd = { .type=MSG_CMD, .seq=1, .t_send_ns=received };
    watching = true;
    int rejected = accept_command(&cmd, received);
    watching = false;
    release_peer();
    void *status;
    if (pthread_join(reader, &status) || status || rejected || g_last_cmd != received)
        return 2;
    printf("deadline_updated=1 wrote_while_peer_owned_mutex=%u\n", violated ? 1u : 0u);
    return violated ? 1 : 0;
}
