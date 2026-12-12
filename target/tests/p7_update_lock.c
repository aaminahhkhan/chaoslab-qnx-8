/* Call the motor's real command acceptance while a competing thread holds its state lock. */
#define main production_motor_main
#include "motor_under_test.c"
#undef main

static atomic_bool started, finished;
static int accepted;

static void *submit(void *unused)
{
    (void)unused;
    uint64_t at = now_ns();
    cmd_msg_t cmd = { .type = MSG_CMD, .seq = 1, .speed_mm_s = 1, .t_send_ns = at };
    atomic_store(&started, true);
    accepted = accept_command(&cmd, at);
    atomic_store(&finished, true);
    return NULL;
}

int main(void)
{
    deadline_pulse_t timer;
    pthread_t worker;
    if (configure_fifo("P7 deadline update", 45) || deadline_pulse_open(&timer) ||
        pthread_mutex_lock(&g_state_mutex) || pthread_create(&worker, NULL, submit, NULL))
        return 2;
    if (wait_for_pulse_deadline(&timer, now_ns() + 5000000ULL))
        return 2;
    const bool entered = atomic_load(&started);
    const bool escaped = atomic_load(&finished);
    pthread_mutex_unlock(&g_state_mutex);
    if (pthread_join(worker, NULL) || !entered || accepted || !g_last_cmd)
        return 2;
    printf("deadline_updated=1 completed_while_locked=%u\n", escaped ? 1u : 0u);
    deadline_pulse_close(&timer);
    return escaped ? 1 : 0;
}
