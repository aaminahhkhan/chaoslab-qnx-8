/* Independent read-only actuator observer and scoped simulated process faults. */
#include <fcntl.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

#include "supervision.h"

typedef struct {
    _Atomic unsigned started;
    clock_stamp_t begin[2];
    uint64_t after[2];
} load_evidence_t;

static int process_load(load_evidence_t *load, unsigned cpu, uint64_t schedule)
{
    deadline_pulse_t pulse;
    if (configure_fifo("independent-test-load", 49) != 0 ||
        ThreadCtl(_NTO_TCTL_RUNMASK, (void *)(uintptr_t)(1u << cpu)) == -1 ||
        SchedGetCpuNum() != cpu || deadline_pulse_open(&pulse) != 0 ||
        wait_for_pulse_deadline(&pulse, schedule) != 0)
        return 1;
    load->begin[cpu] = sample_clocks();
    if (load->begin[cpu].before < schedule)
        return 1;
    atomic_fetch_or_explicit(&load->started, 1u << cpu, memory_order_release);
    while (now_ns() - load->begin[cpu].before < 350000000ULL)
        ;
    load->after[cpu] = now_ns();
    deadline_pulse_close(&pulse);
    return 0;
}

static const char *state_name(unsigned state)
{
    if (state == ACTUATOR_RUNNING)
        return "RUNNING";
    return state == SAFE_ESTOP ? "SAFE_ESTOP" : "STOPPED";
}

static const char *cause_name(unsigned cause)
{
    if (cause == CAUSE_HEARTBEAT)
        return "HEARTBEAT";
    if (cause == CAUSE_COMMAND)
        return "COMMAND";
    return "SUPERVISOR";
}

static uint64_t earlier(uint64_t a, uint64_t b) { return a < b ? a : b; }

int main(int argc, char **argv)
{
    if (argc != 4 && argc != 5)
        return 2;
    const char *mode = argv[1];
    const pid_t robot = supervision_parse_id(argv[3]);
    const pid_t target = argc == 5 ? supervision_parse_id(argv[4]) : robot;
    const bool starve = strcmp(mode, "starve") == 0;
    const bool kill_robot = strcmp(mode, "kill") == 0;
    if (robot < 1 || target < 1 || (!starve && !kill_robot && strcmp(mode, "freeze") && strcmp(mode, "command")))
        return 2;
    if (configure_fifo("independent-observer", 55) != 0)
        return 1;

    int fd = shm_open(argv[2], O_RDONLY, 0);
    if (fd == -1)
        return 1;
    const simulated_actuator_t *actuator = mmap(NULL, sizeof *actuator, PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    if (actuator == MAP_FAILED || actuator->abi != ACTUATOR_ABI ||
        actuator->owner_pid == robot || actuator->owner_pid == target || actuator->owner_pid == getpid())
        return 1;
    deadline_pulse_t observer;
    if (deadline_pulse_open(&observer) != 0)
        return 1;
    const uint64_t ready_by = now_ns() + 5000000000ULL;
    while (atomic_load_explicit(&actuator->mode, memory_order_acquire) != ACTUATOR_RUNNING) {
        if (now_ns() >= ready_by || wait_for_pulse_deadline(&observer, now_ns() + 5000000) != 0)
            return 1;
    }

    clock_stamp_t fault_before = {0}, fault_after = {0};
    const uint64_t start_load = now_ns() + 100000000;
    pid_t workers[2] = {0};
    load_evidence_t *load = NULL;
    if (starve) {
        load = mmap(NULL, sizeof *load, PROT_READ | PROT_WRITE, MAP_SHARED | MAP_ANON, -1, 0);
        if (load == MAP_FAILED)
            return 1;
        atomic_init(&load->started, 0);
        for (unsigned cpu = 0; cpu < 2; ++cpu) {
            workers[cpu] = fork();
            if (workers[cpu] == -1)
                return 1;
            if (workers[cpu] == 0)
                _Exit(process_load(load, cpu, start_load));
        }
        while (atomic_load_explicit(&load->started, memory_order_acquire) != 3) {
            if (now_ns() > start_load + 50000000 ||
                wait_for_pulse_deadline(&observer, now_ns() + 1000000) != 0)
                return 1;
        }
        unsigned first = load->begin[0].before <= load->begin[1].before ? 0 : 1;
        unsigned last = load->begin[0].after >= load->begin[1].after ? 0 : 1;
        fault_before = load->begin[first];
        fault_after = load->begin[last];
    } else {
        fault_before = sample_clocks();
        int rc = kill(target, kill_robot ? SIGKILL : SIGSTOP);
        fault_after = sample_clocks();
        if (rc != 0)
            return 1;
    }

    clock_stamp_t observed_start = {0}, observed_end = {0};
    unsigned measured = ACTUATOR_STOPPED;
    bool observed = false;
    const uint64_t hold_end = fault_after.after + 330000000;
    while (now_ns() < hold_end) {
        if (!observed) {
            observed_start = sample_clocks();
            measured = atomic_load_explicit(&actuator->mode, memory_order_acquire);
            observed_end = sample_clocks();
            observed = measured == SAFE_ESTOP;
        }
        if (wait_for_pulse_deadline(&observer, now_ns() + 1000000) != 0)
            break;
    }

    uint64_t release = now_ns();
    bool held = release >= hold_end;
    if (starve) {
        for (unsigned i = 0; i < 2; ++i) {
            int status;
            if (waitpid(workers[i], &status, 0) != workers[i] || !WIFEXITED(status) ||
                WEXITSTATUS(status))
                held = false;
        }
        release = earlier(load->after[0], load->after[1]);
        printf("load_cpu0_begin=%llu load_cpu1_begin=%llu load_cpu0_end=%llu load_cpu1_end=%llu\n",
               (unsigned long long)load->begin[0].before, (unsigned long long)load->begin[1].before,
               (unsigned long long)load->after[0], (unsigned long long)load->after[1]);
    } else if (!kill_robot) {
        char command[224];
        snprintf(command, sizeof command,
                 "pidin -p %d sched | awk '$1 == %d && $5 == \"STOPPED\" {held=1} "
                 "{print} END {exit !held}'", (int)target, (int)target);
        if (system(command) != 0)
            held = false;
        release = now_ns();
        if (kill(target, SIGCONT) != 0)
            held = false;
    }
    if (wait_for_pulse_deadline(&observer, now_ns() + 100000000) != 0)
        held = false;
    const unsigned final = atomic_load_explicit(&actuator->mode, memory_order_acquire);
    const actuator_stop_t stop = observed ? actuator_latest_stop(actuator) : (actuator_stop_t){0};
    const clock_stamp_t decision = stop.decision;
    const unsigned cause = stop.cause;
    printf("{\"mode\":\"%s\",\"supervisor_pid\":%d,\"output_owner_pid\":%d,\"robot_pid\":%d,"
           "\"fault_before_ns\":%llu,\"fault_after_ns\":%llu,\"decision_before_ns\":%llu,"
           "\"decision_after_ns\":%llu,\"observed_before_ns\":%llu,\"observed_after_ns\":%llu,"
           "\"release_before_ns\":%llu,\"before_state\":\"RUNNING\",\"observed_state\":\"%s\","
           "\"final_state\":\"%s\",\"cause\":\"%s\",\"held_verified\":%s,"
           "\"cycles_per_sec\":%llu,\"decision_cycles\":%llu,\"fault_before_cycles\":%llu,"
           "\"fault_after_cycles\":%llu,\"observed_cycles\":%llu}\n",
           mode, actuator->owner_pid, actuator->owner_pid, (int)robot,
           (unsigned long long)fault_before.before, (unsigned long long)fault_after.after,
           (unsigned long long)decision.before, (unsigned long long)decision.after,
           (unsigned long long)observed_start.before, (unsigned long long)observed_end.after,
           (unsigned long long)release, state_name(measured), state_name(final), cause_name(cause),
           held ? "true" : "false", (unsigned long long)actuator->cycles_per_sec,
           (unsigned long long)decision.cycles, (unsigned long long)fault_before.cycles,
           (unsigned long long)fault_after.cycles, (unsigned long long)observed_end.cycles);
    deadline_pulse_close(&observer);
    munmap((void *)actuator, sizeof *actuator);
    shm_unlink(argv[2]);
    return 0;
}
