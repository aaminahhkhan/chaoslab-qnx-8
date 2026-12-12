/* Exercise the actual compiled Watchdog V2 functions on QNX. */
#include <stdbool.h>
#define main production_motor_main
#include "motor_under_test.c"
#undef main

static int step_realtime;
int __real_clock_gettime(clockid_t id, struct timespec *tv);
int __wrap_clock_gettime(clockid_t id, struct timespec *tv)
{
    int rc = __real_clock_gettime(id, tv);
    if (!rc && id == CLOCK_REALTIME && step_realtime)
        tv->tv_sec++;
    return rc;
}

int main(int argc, char **argv)
{
    if (argc != 2 || configure_fifo("P7 native gate", 45))
        return 2;
    if (!strcmp(argv[1], "M5")) {
        atomic_store(&g_tick_running, true);
        g_state = MOTOR_RUNNING;
        g_last_cmd = now_ns();
        /* No timer was created: exercise the real kernel TimerSettime failure. */
        tick_worker(NULL);
        int error = atomic_load(&g_tick_error);
        printf("timer_error=%d stopped=%d\n", error, g_state == MOTOR_STOPPED);
        return !error ? 2 : g_state == MOTOR_STOPPED ? 0 : 1;
    }
    if (!strcmp(argv[1], "M6")) {
        uint64_t before = now_ns();
        step_realtime = 1;
        uint64_t after = now_ns();
        printf("simulated_realtime_step_ns=1000000000 deadline_clock_delta_ns=%llu\n",
               (unsigned long long)(after - before));
        return after < before || after - before > 100000000 ? 1 : 0;
    }
    if (!strcmp(argv[1], "M8")) {
        log_ev(now_ns(), EV_TICK_LATE, 0, 0);
        const uint64_t start = now_ns();
        const int count = dump_log();
        const uint64_t elapsed = now_ns() - start;
        printf("records=%d export_elapsed_ns=%llu\n", count, (unsigned long long)elapsed);
        return count != 1 ? 2 : elapsed >= CONTROL_IPC_BUDGET_NS ? 1 : 0;
    }
    return 2;
}
