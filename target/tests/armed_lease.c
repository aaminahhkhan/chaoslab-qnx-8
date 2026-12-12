/* Black-box acceptance fixture. Builds against the pre-lease actuator ABI too. */
#include <fcntl.h>
#include <poll.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>
#include "supervision_control.h"

static volatile sig_atomic_t disconnect_requested;

static void request_disconnect(int signal_number)
{
    (void)signal_number;
    disconnect_requested = 1;
}

static void lease_child(int pid, int chid, uint64_t token, int readiness)
{
    if (configure_fifo("test-injector", INJECTOR_PRIORITY) != 0)
        _Exit(1);
    const int link = ConnectAttach(0, pid, chid, _NTO_SIDE_CHANNEL, 0);
    deadline_pulse_t pulse;
    if (link == -1 || deadline_pulse_open(&pulse) || signal(SIGUSR1, request_disconnect) == SIG_ERR)
        _Exit(1);
    const bool accepted = supervision_control(link, SUPERVISION_ARM, token) == 0;
    const char status = accepted ? 'Y' : 'N';
    if (write(readiness, &status, 1) != 1 || !accepted)
        _Exit(2);
    close(readiness);
    uint64_t deadline = now_ns() + ROBOT_PERIOD_NS;
    while (!disconnect_requested) {
        if (supervision_control(link, SUPERVISION_RENEW, token) == -1 ||
            wait_for_pulse_deadline(&pulse, deadline))
            _Exit(3);
        deadline += ROBOT_PERIOD_NS;
        if (deadline <= now_ns())
            deadline = now_ns() + ROBOT_PERIOD_NS;
    }
    ConnectDetach(link);
    /* Remain alive so this mode exercises loss of the connection alone. */
    if (wait_for_pulse_deadline(&pulse, now_ns() + 500000000))
        _Exit(4);
    _Exit(0);
}

static uint64_t await_mode(const simulated_actuator_t *device, deadline_pulse_t *timer,
                           unsigned mode, uint64_t end)
{
    do {
        if (atomic_load_explicit(&device->mode, memory_order_acquire) == mode)
            return now_ns();
        if (wait_for_pulse_deadline(timer, now_ns() + 1000000))
            return 0;
    } while (now_ns() < end);
    return 0;
}

static bool remains(const simulated_actuator_t *device, deadline_pulse_t *timer,
                    unsigned mode, uint64_t period)
{
    const uint64_t end = now_ns() + period;
    do {
        if (atomic_load_explicit(&device->mode, memory_order_acquire) != mode ||
            wait_for_pulse_deadline(timer, now_ns() + 1000000))
            return false;
    } while (now_ns() < end);
    return true;
}

int main(int argc, char **argv)
{
    if (argc != 8)
        return 2;
    const char *mode = argv[1];
    const int sup = supervision_parse_id(argv[3]), chid = supervision_parse_id(argv[4]);
    const int robot = supervision_parse_id(argv[5]);
    const uint64_t token = supervision_capability(argv[6]);
    const int command_source = supervision_parse_id(argv[7]);
    if (sup < 1 || chid < 0 || robot < 1 || robot == sup || command_source < 1 || command_source == sup || command_source == robot || !token)
        return 2;
    if (configure_fifo("lease-observer", 55) != 0)
        return 1;
    int fd = shm_open(argv[2], O_RDONLY, 0);
    if (fd == -1)
        return 1;
    const simulated_actuator_t *device = mmap(NULL, sizeof *device, PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    deadline_pulse_t timer;
    if (device == MAP_FAILED || device->abi != ACTUATOR_ABI || device->owner_pid != sup ||
        deadline_pulse_open(&timer))
        return 1;
    if (!await_mode(device, &timer, ACTUATOR_RUNNING, now_ns() + 5000000000ULL) ||
        !remains(device, &timer, ACTUATOR_RUNNING, 100000000))
        return 1;
    puts("unarmed_baseline=PASS");

    int pipefd[2];
    if (pipe(pipefd) == -1)
        return 1;
    const pid_t injector = fork();
    if (injector == -1)
        return 1;
    if (injector == 0) {
        close(pipefd[0]);
        lease_child(sup, chid, token, pipefd[1]);
    }
    close(pipefd[1]);
    struct pollfd ready = { .fd = pipefd[0], .events = POLLIN };
    char accepted = 0;
    const bool armed = poll(&ready, 1, 1000) > 0 && read(pipefd[0], &accepted, 1) == 1 &&
                       accepted == 'Y';
    close(pipefd[0]);
    if (!armed) {
        puts("arm=REJECTED");
        kill(injector, SIGKILL);
        waitpid(injector, NULL, 0);
        return 1;
    }
    if (!remains(device, &timer, ACTUATOR_RUNNING, 65000000)) {
        kill(injector, SIGKILL);
        waitpid(injector, NULL, 0);
        return 1;
    }

    const int sig = !strcmp(mode, "kill") ? SIGKILL :
                    !strcmp(mode, "disconnect") ? SIGUSR1 : SIGSTOP;
    const clock_stamp_t before = sample_clocks();
    const int delivered = kill(injector, sig);
    const clock_stamp_t after = sample_clocks();
    const uint64_t stop = delivered == 0 ?
        await_mode(device, &timer, SAFE_ESTOP, before.before + 100000000) : 0;
    const bool disconnected_live = sig != SIGUSR1 || kill(injector, 0) == 0;
    printf("lease_fault=%s fault_before_ns=%llu fault_after_ns=%llu observed_ns=%llu cause=%u "
           "owner=%d disconnected_live=%d fault_cycles=%llu\n",
           mode, (unsigned long long)before.before, (unsigned long long)after.after,
           (unsigned long long)stop, stop ? actuator_latest_stop(device).cause : 0, device->owner_pid,
           disconnected_live, (unsigned long long)before.cycles);
    kill(injector, SIGKILL);
    waitpid(injector, NULL, 0);
    if (!stop || !disconnected_live || !remains(device, &timer, SAFE_ESTOP, 100000000))
        return 1;

    int untrusted = ConnectAttach(0, sup, chid, _NTO_SIDE_CHANNEL, 0);
    if (untrusted == -1)
        return 1;
    int denied = supervision_control(untrusted, SUPERVISION_RESET, token ^ 1);
    const int denial = errno;
    ConnectDetach(untrusted);
    if (denied != -1) {
        puts("assertion_failed=unauthorized_reset_accepted");
        return 1;
    }
    if (denial != EPERM || !remains(device, &timer, SAFE_ESTOP, 100000000))
        return 1;
    puts("cleanup_and_untrusted_reset=PASS");

    const int control = ConnectAttach(0, sup, chid, _NTO_SIDE_CHANNEL, 0);
    if (control == -1 || supervision_control(control, SUPERVISION_RESET, token) == -1) {
        perror("explicit reset");
        return 1;
    }
    puts("explicit_reset_accepted=YES");
    ConnectDetach(control);
    if (!remains(device, &timer, ACTUATOR_STOPPED, 250000000)) {
        if (atomic_load_explicit(&device->mode, memory_order_acquire) == ACTUATOR_RUNNING)
            puts("assertion_failed=early_rearm");
        return 1;
    }
    if (kill(command_source, SIGSTOP) == -1)
        return 1;
    const bool interrupted = remains(device, &timer, ACTUATOR_STOPPED, 100000000);
    const uint64_t resumed = now_ns();
    if (kill(command_source, SIGCONT) == -1 || !interrupted ||
        !remains(device, &timer, ACTUATOR_STOPPED, HEALTHY_BASELINE_NS - 10000000))
        return 1;
    const uint64_t run = await_mode(device, &timer, ACTUATOR_RUNNING, resumed + 3000000000ULL);
    if (!run || !remains(device, &timer, ACTUATOR_RUNNING, 65000000)) {
        fputs("healthy re-arm was not observed\n", stderr);
        return 1;
    }
    printf("reset=PASS baseline_after_resume_ns=%llu unarmed_after_reset=PASS\n",
           (unsigned long long)(run - resumed));
    deadline_pulse_close(&timer);
    munmap((void *)device, sizeof *device);
    shm_unlink(argv[2]);
    return 0;
}
