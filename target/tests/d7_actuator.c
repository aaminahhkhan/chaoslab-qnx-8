/* Read-only observation of the independent supervisor's actuator. */
#include <fcntl.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include "supervision.h"

int main(int argc, char **argv)
{
    if (argc != 4 || configure_fifo("actuator observer", 55))
        return 2;
    const int owner = supervision_parse_id(argv[3]);
    int fd = shm_open(argv[2], O_RDONLY, 0);
    if (fd == -1)
        return 2;
    const simulated_actuator_t *device = mmap(NULL, sizeof *device, PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    if (device == MAP_FAILED || device->abi != ACTUATOR_ABI || device->owner_pid != owner)
        return 2;
    if (!strcmp(argv[1], "unlink"))
        return shm_unlink(argv[2]) == 0 ? 0 : 2;
    const bool ready = !strcmp(argv[1], "ready");
    if (!ready && strcmp(argv[1], "observe"))
        return 2;
    deadline_pulse_t timer;
    if (deadline_pulse_open(&timer))
        return 2;
    uint64_t by = now_ns() + 5000000000ULL;
    for (;;) {
        unsigned mode = atomic_load_explicit(&device->mode, memory_order_acquire);
        if (ready && mode == ACTUATOR_RUNNING)
            break;
        if (mode == SAFE_ESTOP) {
            uint64_t observed = now_ns();
            actuator_stop_t stop = actuator_latest_stop(device);
            printf("ACTUATOR owner=%d count=%u cause=%u hz=%llu before=%llu cycles=%llu after=%llu observed=%llu\n",
                   owner, atomic_load(&device->stop_count), stop.cause,
                   (unsigned long long)device->cycles_per_sec, (unsigned long long)stop.decision.before,
                   (unsigned long long)stop.decision.cycles, (unsigned long long)stop.decision.after,
                   (unsigned long long)observed);
            return ready ? 1 : 0;
        }
        if (now_ns() >= by || wait_for_pulse_deadline(&timer, now_ns() + 1000000))
            return 2;
    }
    deadline_pulse_close(&timer);
    return 0;
}
