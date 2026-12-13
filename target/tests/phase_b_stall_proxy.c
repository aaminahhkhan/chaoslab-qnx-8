/* Forward real nav commands until a test deliberately withholds receive or reply. */
#include <stdio.h>
#include <string.h>
#include <sys/dispatch.h>
#include <sys/iomsg.h>
#include <sys/syspage.h>
#include "realtime.h"

enum { FORWARDED_COMMANDS = 100 };

int main(int argc, char **argv)
{
    if (argc != 2 || (strcmp(argv[1], "send") && strcmp(argv[1], "reply")))
        return 2;
    if (configure_fifo("stall-proxy", 45) != 0)
        return 1;

    int motor = name_open("chaos_motor_backend", 0);
    if (motor == -1)
        return 1;
    name_attach_t *front = name_attach(NULL, MOTOR_NAME, 0);
    if (!front)
        return 1;
    deadline_pulse_t pulse;
    if (deadline_pulse_open(&pulse) != 0)
        return 1;
    int accepted = 0;
    const int reply_stall = strcmp(argv[1], "reply") == 0;
    uint64_t onset = 0;
    while (!onset) {
        if (!reply_stall && accepted == FORWARDED_COMMANDS) {
            onset = now_ns();
            break;
        }
        cmd_msg_t cmd;
        uint64_t deadline = now_ns() + 2000000000ULL;
        if (TimerTimeout(CLOCK_MONOTONIC, TIMER_ABSTIME | _NTO_TIMEOUT_RECEIVE,
                         NULL, &deadline, NULL) == -1)
            return 1;
        rcvid_t rcvid = MsgReceive(front->chid, &cmd, sizeof cmd, NULL);
        if (rcvid == -1)
            return 1;
        if (rcvid == 0)
            continue;
        if ((uint16_t)cmd.type == _IO_CONNECT) {
            MsgReply(rcvid, 0, NULL, 0);
            continue;
        }
        if (cmd.type != MSG_CMD) {
            MsgError(rcvid, ENOSYS);
            continue;
        }
        if (reply_stall && accepted == FORWARDED_COMMANDS) {
            onset = now_ns();
            break;
        }
        reply_t reply;
        if (send_with_timeout(motor, &cmd, sizeof cmd, &reply, sizeof reply,
                              COMMAND_IPC_BUDGET_NS) == -1 ||
            MsgReply(rcvid, 0, &reply, sizeof reply) == -1)
            return 1;
        accepted++;
    }
    printf("stall=%s onset_ns=%llu onset_cycles=%llu cycles_per_sec=%llu forwarded=%d\n",
           argv[1], (unsigned long long)onset, (unsigned long long)ClockCycles(),
           (unsigned long long)SYSPAGE_ENTRY(qtime)->cycles_per_sec, accepted);
    fflush(stdout);
    int rc = wait_for_pulse_deadline(&pulse, onset + 250000000ULL);
    deadline_pulse_close(&pulse);
    name_detach(front, 0);
    name_close(motor);
    return rc ? 1 : 0;
}

