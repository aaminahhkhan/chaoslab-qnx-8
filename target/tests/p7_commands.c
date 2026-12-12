#include <stdio.h>
#include <sys/dispatch.h>
#include "realtime.h"

static int send_command(int coid, unsigned sequence, uint64_t timestamp)
{
    cmd_msg_t command = { .type = MSG_CMD, .seq = sequence, .speed_mm_s = 500,
                          .t_send_ns = timestamp };
    reply_t reply;
    if (send_with_timeout(coid, &command, sizeof command, &reply, sizeof reply,
                          COMMAND_IPC_BUDGET_NS) == -1)
        return -1;
    return (int)reply.status;
}

int main(void)
{
    if (configure_fifo("P7 command fixture", 45) != 0)
        return 1;
    const int coid = name_open(MOTOR_NAME, 0);
    deadline_pulse_t timer;
    if (coid == -1 || deadline_pulse_open(&timer))
        return 1;
    const int stale_reply = send_command(coid, 0, now_ns() - 100000000ULL);
    if (stale_reply < 0)
        return 1;
    printf("expired_reply=%d\n", stale_reply);
    for (unsigned sequence = 1; sequence <= 7; ++sequence) {
        if (sequence == 3 && wait_for_pulse_deadline(&timer, now_ns() + 50000000ULL))
            return 1;
        if (send_command(coid, sequence, now_ns()) != 0)
            return 1;
        if (wait_for_pulse_deadline(&timer, now_ns() + 2000000ULL))
            return 1;
    }
    deadline_pulse_close(&timer);
    name_close(coid);
    return 0;
}
