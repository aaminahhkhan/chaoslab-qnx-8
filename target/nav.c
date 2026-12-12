/* Publish simulated navigation commands on an absolute monotonic pulse schedule. */
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include <sys/dispatch.h>
#include "realtime.h"

#define NAV_PRIO 30
#define PERIOD_NS 10000000ULL
#define OPEN_RETRY_NS 100000000ULL

int main(void)
{
    if (configure_fifo("nav", NAV_PRIO) != 0)
        return 1;

    deadline_pulse_t pulse;
    int rc = deadline_pulse_open(&pulse);
    if (rc != 0) {
        fprintf(stderr, "nav: timer setup: %s\n", strerror(rc));
        return 1;
    }

    int coid;
    while ((coid = name_open(MOTOR_NAME, 0)) == -1) {
        rc = wait_for_pulse_deadline(&pulse, now_ns() + OPEN_RETRY_NS);
        if (rc != 0) {
            fprintf(stderr, "nav: startup pulse: %s\n", strerror(rc));
            deadline_pulse_close(&pulse);
            return 1;
        }
    }

    FILE *pf = fopen("/tmp/nav.pid", "w");
    if (pf) { fprintf(pf, "%d\n", (int)getpid()); fclose(pf); }

    uint64_t next = now_ns() + PERIOD_NS;
    uint32_t seq = 0;
    for (;;) {
        rc = wait_for_pulse_deadline(&pulse, next);
        if (rc != 0) {
            fprintf(stderr, "nav: command pulse: %s\n", strerror(rc));
            break;
        }

        cmd_msg_t c = { .type = MSG_CMD, .seq = seq++,
                        .speed_mm_s = 500, .t_send_ns = now_ns() };
        reply_t r;
        if (send_with_timeout(coid, &c, sizeof c, &r, sizeof r, COMMAND_IPC_BUDGET_NS) == -1) {
            perror("nav: command send/reply");
            break;
        }
        /* Skip elapsed slots so a pause cannot produce a burst of recovery commands. */
        uint64_t sent = now_ns();
        if (sent >= next)
            next += (sent - next) / PERIOD_NS * PERIOD_NS;
        next += PERIOD_NS;
    }

    name_close(coid);
    deadline_pulse_close(&pulse);
    return 1;
}
