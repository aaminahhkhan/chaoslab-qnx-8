/* Robot simulation sends heartbeat/command evidence but cannot enable the actuator. */
#include <stdbool.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "supervision.h"

static int command_source(int connection)
{
    deadline_pulse_t pulse;
    if (deadline_pulse_open(&pulse) != 0)
        return 1;
    uint64_t next = now_ns() + ROBOT_PERIOD_NS;
    supervision_frame_t frame = { .kind = SUPERVISION_COMMAND };
    while (wait_for_pulse_deadline(&pulse, next) == 0) {
        frame.sent_ns = now_ns();
        frame.command_ns = frame.sent_ns;
        ++frame.sequence;
        if (send_with_timeout(connection, &frame, sizeof frame, NULL, 0, COMMAND_IPC_BUDGET_NS) == -1)
            break;
        uint64_t now = now_ns();
        if (now >= next)
            next += (now - next) / ROBOT_PERIOD_NS * ROBOT_PERIOD_NS;
        next += ROBOT_PERIOD_NS;
    }
    deadline_pulse_close(&pulse);
    return 1;
}

static int robot_sim(int connection)
{
    int channel = ChannelCreate(_NTO_CHF_FIXED_PRIORITY | _NTO_CHF_DISCONNECT);
    if (channel == -1 || supervision_periodic_timer(channel, ROBOT_PRIORITY, ROBOT_PERIOD_NS) == -1)
        return 1;
    printf("ROBOT_READY pid=%d chid=%d\n", (int)getpid(), channel);
    fflush(stdout);
    uint64_t command_ns = 0;
    pid_t command_pid = 0;
    uint32_t command_sequence = 0;
    supervision_frame_t heartbeat = { .kind = SUPERVISION_HEARTBEAT };
    for (;;) {
        union { struct _pulse pulse; supervision_frame_t frame; } input;
        struct _msg_info info;
        uint64_t deadline = now_ns() + 2 * ROBOT_PERIOD_NS;
        if (TimerTimeout(CLOCK_MONOTONIC, TIMER_ABSTIME | _NTO_TIMEOUT_RECEIVE,
                         NULL, &deadline, NULL) == -1)
            return 1;
        const rcvid_t rcvid = MsgReceive(channel, &input, sizeof input, &info);
        if (rcvid == -1) {
            if (errno == EINTR)
                continue;
            return 1;
        }
        if (rcvid == 0) {
            if (input.pulse.code == _PULSE_CODE_DISCONNECT)
                ConnectDetach(input.pulse.scoid);
            if (input.pulse.code != SUPERVISION_TICK)
                continue;
            heartbeat.sent_ns = now_ns();
            heartbeat.command_ns = command_ns;
            ++heartbeat.sequence;
            if (send_with_timeout(connection, &heartbeat, sizeof heartbeat, NULL, 0,
                                  COMMAND_IPC_BUDGET_NS) == -1)
                return 1;
            continue;
        }
        if (info.msglen != sizeof input.frame || info.srcmsglen != sizeof input.frame ||
            input.frame.kind != SUPERVISION_COMMAND ||
            input.frame.command_ns != input.frame.sent_ns ||
            !supervision_fresh(now_ns(), input.frame.sent_ns, ACTUATOR_COMMAND_BUDGET_NS) ||
            (command_pid && (info.pid != command_pid || input.frame.sequence <= command_sequence ||
                             input.frame.sent_ns <= command_ns))) {
            MsgError(rcvid, EINVAL);
            continue;
        }
        command_pid = info.pid;
        command_sequence = input.frame.sequence;
        command_ns = input.frame.sent_ns;
        MsgReply(rcvid, 0, NULL, 0);
    }
}

int main(int argc, char **argv)
{
    const bool command = argc == 4 && strcmp(argv[1], "command") == 0;
    if (argc != 3 && !command)
        return 2;
    const int pid = supervision_parse_id(argv[argc - 2]);
    const int chid = supervision_parse_id(argv[argc - 1]);
    if (pid < 1 || chid < 0)
        return 2;
    if (configure_fifo(command ? "command_source" : "robot_sim",
                       command ? COMMAND_SOURCE_PRIORITY : ROBOT_PRIORITY) != 0)
        return 1;
    const int connection = ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, 0);
    if (connection == -1)
        return 1;
    int result = command ? command_source(connection) : robot_sim(connection);
    ConnectDetach(connection);
    return result;
}
