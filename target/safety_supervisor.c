/* Independent owner of the simulated actuator's normally-off interlock. */
#include <stdbool.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <unistd.h>
#include "supervision_control.h"
#ifndef CHAOSLAB_NO_RECORDER
#include "flight_recorder.h"
#define RECORDER 1
#else
#define RECORDER 0
#endif

#if RECORDER
#define FR_NOTE(state, type, peer, a, b) \
    do { if ((state)->ring) fr_record((state)->ring, (type), (peer), (a), (b)); } while (0)
#else
#define FR_NOTE(state, type, peer, a, b) ((void)0)
#endif

typedef struct {
    simulated_actuator_t *actuator;
    pid_t robot_pid;
    uint32_t sequence;
    uint64_t heartbeat_ns;
    uint64_t command_ns;
    uint64_t baseline_ns;
    uint64_t capability;
    uint64_t lease_ns;
    uint64_t last_control_ns;
    pid_t injector_pid;
    int injector_scoid;
#if RECORDER
    fr_ring_t *ring;
#endif
    uint64_t last_tick_ns;
} supervisor_t;

static void latch(supervisor_t *state, enum stop_cause cause)
{
    if (atomic_load_explicit(&state->actuator->mode, memory_order_relaxed) == SAFE_ESTOP)
        return;
    const unsigned count = atomic_load_explicit(&state->actuator->stop_count, memory_order_relaxed);
    const clock_stamp_t decision = sample_clocks();
#if RECORDER
    if (state->ring)
        fr_trigger_at(state->ring, FR_STOP, 0, cause, decision.after, decision.before, decision.cycles);
#endif
    if (count < ACTUATOR_MAX_STOPS) {
        state->actuator->stops[count] = (actuator_stop_t){cause, decision};
        atomic_store_explicit(&state->actuator->stop_count, count + 1, memory_order_release);
    }
    atomic_store_explicit(&state->actuator->mode, SAFE_ESTOP, memory_order_release);
}

static void check_deadlines(supervisor_t *state, uint64_t now)
{
    const unsigned mode = atomic_load_explicit(&state->actuator->mode, memory_order_relaxed);
    if (mode == SAFE_ESTOP)
        return;
    const bool heartbeat = supervision_fresh(now, state->heartbeat_ns, HEARTBEAT_BUDGET_NS);
    const bool command = supervision_fresh(now, state->command_ns, ACTUATOR_COMMAND_BUDGET_NS);
    if (mode == ACTUATOR_RUNNING) {
        if (state->injector_pid && !supervision_fresh(now, state->lease_ns, INJECTOR_LEASE_NS))
            latch(state, CAUSE_INJECTOR_LOSS);
        else if (!heartbeat || !command)
            latch(state, !heartbeat ? CAUSE_HEARTBEAT : CAUSE_COMMAND);
    } else if (!heartbeat || !command) {
        state->baseline_ns = 0;
    }
}

static void receive_heartbeat(supervisor_t *state, const supervision_frame_t *frame,
                              const struct _msg_info *info, rcvid_t rcvid, uint64_t now)
{
    if (info->msglen != sizeof *frame || info->srcmsglen != sizeof *frame ||
        frame->kind != SUPERVISION_HEARTBEAT ||
        !supervision_fresh(now, frame->sent_ns, HEARTBEAT_BUDGET_NS) ||
        frame->command_ns > frame->sent_ns ||
        (state->robot_pid && (info->pid != state->robot_pid ||
                             frame->sequence <= state->sequence ||
                             frame->sent_ns <= state->heartbeat_ns))) {
#if RECORDER
        if (state->ring)
            fr_record(state->ring, FR_REJECT, info->pid, frame->kind, EINVAL);
#endif
        MsgError(rcvid, EINVAL);
        return;
    }
#if RECORDER
    if (state->ring)
        fr_record(state->ring, FR_HEARTBEAT, info->pid, frame->sequence, now - frame->sent_ns);
#endif
    state->robot_pid = info->pid;
    state->sequence = frame->sequence;
    state->heartbeat_ns = frame->sent_ns;
    state->command_ns = frame->command_ns;
    if (atomic_load_explicit(&state->actuator->mode, memory_order_relaxed) == ACTUATOR_STOPPED) {
        if (!supervision_fresh(now, frame->command_ns, ACTUATOR_COMMAND_BUDGET_NS)) {
            state->baseline_ns = 0;
        } else {
            if (!state->baseline_ns)
                state->baseline_ns = now;
            if (now - state->baseline_ns >= HEALTHY_BASELINE_NS)
                atomic_store_explicit(&state->actuator->mode, ACTUATOR_RUNNING, memory_order_release);
        }
    }
    MsgReply(rcvid, 0, NULL, 0);
}

static void clear_lease(supervisor_t *state)
{
    state->injector_pid = 0;
    state->injector_scoid = -1;
    state->lease_ns = 0;
}

static void receive_control(supervisor_t *state, const supervision_frame_t *frame,
                            const struct _msg_info *info, rcvid_t rcvid, uint64_t now)
{
    if (!state->capability || frame->command_ns != state->capability) {
        FR_NOTE(state, FR_REJECT, info->pid, frame->kind, EPERM);
        MsgError(rcvid, EPERM);
        return;
    }
    if (!supervision_fresh(now, frame->sent_ns, INJECTOR_LEASE_NS) ||
        frame->sent_ns <= state->last_control_ns) {
        FR_NOTE(state, FR_REJECT, info->pid, frame->kind, EINVAL);
        MsgError(rcvid, EINVAL);
        return;
    }
    const unsigned mode = atomic_load_explicit(&state->actuator->mode, memory_order_relaxed);
    const bool owner = state->injector_pid == info->pid && state->injector_scoid == info->scoid;
    switch (frame->kind) {
    case SUPERVISION_ARM:
        if (mode != ACTUATOR_RUNNING || state->injector_pid)
            goto rejected;
        state->injector_pid = info->pid;
        state->injector_scoid = info->scoid;
        state->lease_ns = frame->sent_ns;
        break;
    case SUPERVISION_RENEW:
        if (mode != ACTUATOR_RUNNING || !owner)
            goto rejected;
        state->lease_ns = frame->sent_ns;
        break;
    case SUPERVISION_DISARM:
        if (mode != ACTUATOR_RUNNING || !owner)
            goto rejected;
        clear_lease(state);
        break;
    case SUPERVISION_RESET:
        if (mode != SAFE_ESTOP ||
            atomic_load_explicit(&state->actuator->stop_count, memory_order_relaxed) >= ACTUATOR_MAX_STOPS)
            goto rejected;
        clear_lease(state);
        state->baseline_ns = 0;
        atomic_store_explicit(&state->actuator->mode, ACTUATOR_STOPPED, memory_order_release);
#if RECORDER
        if (state->ring && fr_rearm(state->ring) != 0)
            FR_NOTE(state, FR_REJECT, info->pid, SUPERVISION_RESET, EBUSY);
#endif
        break;
    default:
        goto rejected;
    }
    state->last_control_ns = frame->sent_ns;
    FR_NOTE(state, FR_CONTROL, info->pid, frame->kind, 0);
    MsgReply(rcvid, 0, NULL, 0);
    return;
rejected:
    FR_NOTE(state, FR_REJECT, info->pid, frame->kind, EBUSY);
    MsgError(rcvid, EBUSY);
}

int main(int argc, char **argv)
{
    if ((argc != 2 && argc != 3) || argv[1][0] != '/')
        return 2;
    const uint64_t capability = argc == 3 ? supervision_capability(argv[2]) : 0;
    if (argc == 3 && !capability)
        return 2;
    if (configure_fifo("safety_supervisor", SUPERVISOR_PRIORITY) != 0)
        return 1;
    const int storage = shm_open(argv[1], O_CREAT | O_EXCL | O_RDWR, 0644);
    if (storage == -1)
        return 1;
    if (ftruncate(storage, sizeof(simulated_actuator_t)) == -1) {
        close(storage);
        shm_unlink(argv[1]);
        return 1;
    }
    simulated_actuator_t *actuator = mmap(NULL, sizeof *actuator, PROT_READ | PROT_WRITE,
                                         MAP_SHARED, storage, 0);
    close(storage);
    if (actuator == MAP_FAILED) {
        shm_unlink(argv[1]);
        return 1;
    }
    atomic_init(&actuator->mode, ACTUATOR_STOPPED);
    atomic_init(&actuator->stop_count, 0);
    actuator->abi = ACTUATOR_ABI;
    actuator->owner_pid = getpid();
    actuator->cycles_per_sec = cycle_frequency();
    supervisor_t state = { .actuator = actuator, .capability = capability, .injector_scoid = -1 };
#if RECORDER
    char ring_name[NAME_MAX];
    if (snprintf(ring_name, sizeof ring_name, "%s-fr", argv[1]) >= (int)sizeof ring_name)
        return 1;
    const int ring_fd = shm_open(ring_name, O_CREAT | O_EXCL | O_RDWR, 0644);
    if (ring_fd == -1) {
        shm_unlink(argv[1]);
        return 1;
    }
    if (ftruncate(ring_fd, (off_t)fr_ring_bytes(FR_CAPACITY)) == -1) {
        close(ring_fd);
        shm_unlink(ring_name);
        shm_unlink(argv[1]);
        return 1;
    }
    state.ring = mmap(NULL, fr_ring_bytes(FR_CAPACITY), PROT_READ | PROT_WRITE, MAP_SHARED, ring_fd, 0);
    close(ring_fd);
    if (state.ring == MAP_FAILED) {
        shm_unlink(ring_name);
        shm_unlink(argv[1]);
        return 1;
    }
    fr_init(state.ring, FR_CAPACITY, actuator->cycles_per_sec);
#endif
    const int channel = ChannelCreate(_NTO_CHF_FIXED_PRIORITY | _NTO_CHF_DISCONNECT);
    if (channel == -1 || !atomic_is_lock_free(&actuator->mode) || !actuator->cycles_per_sec ||
        supervision_periodic_timer(channel, SUPERVISOR_PRIORITY, SUPERVISOR_PERIOD_NS) == -1) {
        latch(&state, CAUSE_SUPERVISOR);
        return 1;
    }
    printf("SUPERVISOR_READY pid=%d chid=%d\n", actuator->owner_pid, channel);
    fflush(stdout);
    for (;;) {
        union { struct _pulse pulse; supervision_frame_t frame; } input;
        struct _msg_info info;
        uint64_t deadline = now_ns() + 2 * SUPERVISOR_PERIOD_NS;
        if (TimerTimeout(CLOCK_MONOTONIC, TIMER_ABSTIME | _NTO_TIMEOUT_RECEIVE,
                         NULL, &deadline, NULL) == -1)
            break;
        rcvid_t rcvid = MsgReceive(channel, &input, sizeof input, &info);
        int error = errno;
        const uint64_t now = now_ns();
        check_deadlines(&state, now);
        if (rcvid == -1) {
            if (error == EINTR)
                continue;
            break;
        }
        if (rcvid == 0) {
            if (input.pulse.code == SUPERVISION_TICK) {
                FR_NOTE(&state, FR_TICK, 0, state.last_tick_ns ? now - state.last_tick_ns : 0, 0);
                state.last_tick_ns = now;
            }
            if (input.pulse.code == _PULSE_CODE_DISCONNECT) {
                if (state.injector_pid && state.injector_scoid == input.pulse.scoid)
                    latch(&state, CAUSE_INJECTOR_LOSS);
                ConnectDetach(input.pulse.scoid);
            }
            continue;
        }
        if (info.msglen != sizeof input.frame || info.srcmsglen != sizeof input.frame) {
            MsgError(rcvid, EINVAL);
        } else if (input.frame.kind == SUPERVISION_HEARTBEAT) {
            receive_heartbeat(&state, &input.frame, &info, rcvid, now);
        } else {
            receive_control(&state, &input.frame, &info, rcvid, now);
        }
    }
    latch(&state, CAUSE_SUPERVISOR);
    return 1;
}
