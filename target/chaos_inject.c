/* Priority-45 injector helper started by the resource manager. It is the only path from /dev/chaoslab
 * to a fault: it takes the supervisor's lease (capability token), applies the fault with a dual-clock
 * bracket, keeps the lease alive briefly, then releases it. Tier 1 and 2 never see the RM directly.
 *   chaos_inject kill SUP_PID SUP_CHID TOKEN ROBOT_PID */
#include <signal.h>
#include <stdio.h>
#include "supervision_control.h"

enum { LEASE_HOLD_NS = 300000000 };

int main(int argc, char **argv)
{
    if (argc != 6 || strcmp(argv[1], "kill") != 0)
        return 2;
    const int pid = supervision_parse_id(argv[2]), chid = supervision_parse_id(argv[3]);
    const uint64_t token = supervision_capability(argv[4]);
    const int robot = supervision_parse_id(argv[5]);
    if (pid < 1 || chid < 0 || !token || robot < 2 || configure_fifo("chaos_inject", INJECTOR_PRIORITY) != 0)
        return 1;
    const int connection = ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, 0);
    deadline_pulse_t pulse;
    if (connection == -1 || deadline_pulse_open(&pulse) != 0)
        return 1;
    if (supervision_control(connection, SUPERVISION_ARM, token) == -1) {
        perror("ARM refused");
        return 1;
    }
    const clock_stamp_t before = sample_clocks();
    const int killed = kill((pid_t)robot, SIGKILL);
    const clock_stamp_t after = sample_clocks();
    printf("FAULT_CLOCK hz=%llu before=%llu,%llu,%llu after=%llu,%llu,%llu\n",
           (unsigned long long)cycle_frequency(),
           (unsigned long long)before.before, (unsigned long long)before.cycles,
           (unsigned long long)before.after, (unsigned long long)after.before,
           (unsigned long long)after.cycles, (unsigned long long)after.after);
    fflush(stdout);
    /* Hold the lease until the supervisor has latched on the dead robot, then disarm. After SAFE_ESTOP
     * further renewals and the disarm are refused by design; that is expected and ignored. */
    const uint64_t end = now_ns() + LEASE_HOLD_NS;
    uint64_t deadline = now_ns() + ROBOT_PERIOD_NS;
    while (deadline < end && wait_for_pulse_deadline(&pulse, deadline) == 0) {
        (void)supervision_control(connection, SUPERVISION_RENEW, token);
        deadline += ROBOT_PERIOD_NS;
    }
    (void)supervision_control(connection, SUPERVISION_DISARM, token);
    deadline_pulse_close(&pulse);
    ConnectDetach(connection);
    return killed == 0 ? 0 : 1;
}
