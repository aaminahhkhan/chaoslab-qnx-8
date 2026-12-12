/* The only normal source of lease refreshes. Loss of this process fails closed. */
#include <signal.h>
#include "supervision_control.h"

static volatile sig_atomic_t disarm_requested;

static void request_disarm(int signal_number)
{
    (void)signal_number;
    disarm_requested = 1;
}

int main(int argc, char **argv)
{
    if (argc != 5 || (strcmp(argv[1], "arm") && strcmp(argv[1], "reset")))
        return 2;
    const int pid = supervision_parse_id(argv[2]), chid = supervision_parse_id(argv[3]);
    const uint64_t token = supervision_capability(argv[4]);
    if (pid < 1 || chid < 0 || !token || configure_fifo("injector_lease", INJECTOR_PRIORITY) != 0)
        return 1;
    const int connection = ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, 0);
    if (connection == -1)
        return 1;
    if (strcmp(argv[1], "reset") == 0) {
        const int status = supervision_control(connection, SUPERVISION_RESET, token);
        ConnectDetach(connection);
        return status == 0 ? 0 : 1;
    }
    deadline_pulse_t pulse;
    if (deadline_pulse_open(&pulse) || signal(SIGUSR2, request_disarm) == SIG_ERR ||
        supervision_control(connection, SUPERVISION_ARM, token) == -1)
        return 1;
    puts("INJECTOR_ARMED");
    fflush(stdout);
    uint64_t deadline = now_ns() + ROBOT_PERIOD_NS;
    int result = 1;
    while (wait_for_pulse_deadline(&pulse, deadline) == 0) {
        if (disarm_requested) {
            result = supervision_control(connection, SUPERVISION_DISARM, token) != 0;
            break;
        }
        if (supervision_control(connection, SUPERVISION_RENEW, token) == -1)
            break;
        deadline += ROBOT_PERIOD_NS;
        if (deadline <= now_ns())
            deadline = now_ns() + ROBOT_PERIOD_NS;
    }
    deadline_pulse_close(&pulse);
    ConnectDetach(connection);
    return result;
}
