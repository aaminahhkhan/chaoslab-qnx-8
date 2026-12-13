/* Black-box flight recorder ring (plan section 23).
 *
 * One ring lives in POSIX shared memory per critical process (here: the safety
 * supervisor, which owns every STOP/SAFE_ESTOP decision). A separate Tier-4
 * process maps it, so a dump survives the death of the producer.
 *
 * Single producer, never blocks, makes no system call except the two clock reads
 * and one SchedGet. Each slot is a seqlock: gen is odd while being written and
 * 2*seq once published. Sequence numbers are 64-bit and never reset. A trigger
 * freezes the ring; later events are counted in lost_after_freeze, never silently
 * dropped. Re-arming is refused until the drain has acknowledged the trigger.
 *
 * The ring is sized by time: capacity >= max(1000, FR_WINDOW_S * FR_DESIGN_RATE_HZ).
 * The supervisor emits ~200 ticks/s + ~100 heartbeats/s; FR_DESIGN_RATE_HZ gives
 * 2x headroom over that (plus rare control frames). */
#ifndef CHAOSLAB_FLIGHT_RECORDER_H
#define CHAOSLAB_FLIGHT_RECORDER_H
#include <pthread.h>
#include <sched.h>
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include <sys/neutrino.h>
#include "chaos_proto.h"

enum {
    FR_DESIGN_RATE_HZ = 600,
    FR_WINDOW_S = 10,
    FR_CAPACITY = 8192,
    FR_VERSION = 1,
    FR_MAGIC = 0x43464c52,
};
_Static_assert(FR_CAPACITY >= 1000 && FR_CAPACITY >= FR_WINDOW_S * FR_DESIGN_RATE_HZ,
               "flight recorder must cover its window at the design rate");
_Static_assert((FR_CAPACITY & (FR_CAPACITY - 1)) == 0, "capacity must be a power of two");

enum fr_event { FR_TICK = 1, FR_HEARTBEAT, FR_CONTROL, FR_STOP, FR_REJECT };

typedef struct {
    _Atomic uint64_t gen;
    uint64_t seq, cycles, mono_ns, a, b;
    uint32_t type, tid;
    int32_t priority, peer;
} fr_slot_t;

typedef struct {
    uint32_t magic, version, capacity, design_rate_hz;
    uint64_t cycles_per_sec;
    _Atomic uint64_t head;              /* number of events ever recorded */
    _Atomic uint32_t frozen;
    _Atomic uint64_t trigger_seq, lost_after_freeze, drained_seq;
    fr_slot_t slots[];
} fr_ring_t;

typedef struct {
    uint64_t count, overwritten, lost_after_freeze, torn, gaps, trigger_seq;
    int frozen;
} fr_snapshot_t;

static inline size_t fr_ring_bytes(uint32_t capacity)
{
    return sizeof(fr_ring_t) + (size_t)capacity * sizeof(fr_slot_t);
}

static inline void fr_init(fr_ring_t *ring, uint32_t capacity, uint64_t cycles_per_sec)
{
    memset(ring, 0, fr_ring_bytes(capacity));
    ring->magic = FR_MAGIC;
    ring->version = FR_VERSION;
    ring->capacity = capacity;
    ring->design_rate_hz = FR_DESIGN_RATE_HZ;
    ring->cycles_per_sec = cycles_per_sec;
}

static inline int fr_current_priority(void)
{
    struct sched_param param = {0};
    if (SchedGet(0, 0, &param) == -1)
        return 0;
    return param.sched_curpriority ? param.sched_curpriority : param.sched_priority;
}

/* Returns the event's sequence number, or 0 when the ring is frozen (loss counted). */
static inline uint64_t fr_record_at(fr_ring_t *ring, uint32_t type, int32_t peer, uint64_t a, uint64_t b,
                                    uint64_t mono_ns, uint64_t cycles)
{
    const uint64_t head = atomic_load_explicit(&ring->head, memory_order_relaxed);
    if (atomic_load_explicit(&ring->frozen, memory_order_acquire)) {
        atomic_fetch_add_explicit(&ring->lost_after_freeze, 1, memory_order_relaxed);
        return 0;
    }
    const uint64_t seq = head + 1;
    fr_slot_t *slot = &ring->slots[head & (ring->capacity - 1)];
    atomic_store_explicit(&slot->gen, 2 * seq - 1, memory_order_relaxed);
    atomic_thread_fence(memory_order_release);
#ifdef FR_TEST_AFTER_GEN_STORE
    FR_TEST_AFTER_GEN_STORE(ring, slot);   /* test seam: runs while the slot is half written; not defined in production builds */
#endif
    slot->seq = seq;
    slot->cycles = cycles;
    slot->mono_ns = mono_ns;
    slot->type = type;
    slot->tid = (uint32_t)pthread_self();
    slot->priority = fr_current_priority();
    slot->peer = peer;
    slot->a = a;
    slot->b = b;
    atomic_store_explicit(&slot->gen, 2 * seq, memory_order_release);
    atomic_store_explicit(&ring->head, seq, memory_order_release);
    return seq;
}

static inline uint64_t fr_record(fr_ring_t *ring, uint32_t type, int32_t peer, uint64_t a, uint64_t b)
{
    const uint64_t mono = now_ns();
    return fr_record_at(ring, type, peer, a, b, mono, ClockCycles());
}

static inline void fr_trigger_at(fr_ring_t *ring, uint32_t type, int32_t peer, uint64_t a, uint64_t b,
                                 uint64_t mono_ns, uint64_t cycles)
{
    const uint64_t seq = fr_record_at(ring, type, peer, a, b, mono_ns, cycles);
    if (!seq)
        return;
    atomic_store_explicit(&ring->trigger_seq, seq, memory_order_relaxed);
    atomic_store_explicit(&ring->frozen, 1, memory_order_release);
}

static inline void fr_trigger(fr_ring_t *ring, uint32_t type, int32_t peer, uint64_t a, uint64_t b)
{
    const uint64_t mono = now_ns();
    fr_trigger_at(ring, type, peer, a, b, mono, ClockCycles());
}

static inline void fr_mark_drained(fr_ring_t *ring)
{
    atomic_store_explicit(&ring->drained_seq,
                          atomic_load_explicit(&ring->trigger_seq, memory_order_acquire),
                          memory_order_release);
}

/* 0 = recording again (or never frozen); -1 = refused because the dump is not acknowledged. */
static inline int fr_rearm(fr_ring_t *ring)
{
    if (!atomic_load_explicit(&ring->frozen, memory_order_acquire))
        return 0;
    if (atomic_load_explicit(&ring->drained_seq, memory_order_acquire) !=
        atomic_load_explicit(&ring->trigger_seq, memory_order_acquire))
        return -1;
    atomic_store_explicit(&ring->frozen, 0, memory_order_release);
    return 0;
}

/* Copies every readable event in sequence order into events[capacity].
 * torn: slots seen mid-write or changed during the copy; gaps: sequence numbers
 * missing between returned events; overwritten: events lost to wrap before the read. */
static inline void fr_snapshot(const fr_ring_t *ring, fr_slot_t *events, fr_snapshot_t *out)
{
    memset(out, 0, sizeof *out);
    const uint64_t head = atomic_load_explicit(&ring->head, memory_order_acquire);
    const uint32_t capacity = ring->capacity;
    const uint64_t first = head > capacity ? head - capacity + 1 : 1;
    out->frozen = (int)atomic_load_explicit(&ring->frozen, memory_order_acquire);
    out->trigger_seq = atomic_load_explicit(&ring->trigger_seq, memory_order_relaxed);
    out->lost_after_freeze = atomic_load_explicit(&ring->lost_after_freeze, memory_order_relaxed);
    out->overwritten = first - 1;
    uint64_t previous = 0;
    for (uint64_t seq = first; seq <= head; ++seq) {
        const fr_slot_t *slot = &ring->slots[(seq - 1) & (capacity - 1)];
        const uint64_t before = atomic_load_explicit(&slot->gen, memory_order_acquire);
        if (before != 2 * seq) {
            if (!(before & 1) && before > 2 * seq)
                ++out->overwritten;        /* producer lapped us while we read */
            else
                ++out->torn;
            continue;
        }
        fr_slot_t copy = {0};
        copy.seq = slot->seq; copy.cycles = slot->cycles; copy.mono_ns = slot->mono_ns;
        copy.type = slot->type; copy.tid = slot->tid; copy.priority = slot->priority;
        copy.peer = slot->peer; copy.a = slot->a; copy.b = slot->b;
        atomic_thread_fence(memory_order_acquire);
        if (atomic_load_explicit(&slot->gen, memory_order_relaxed) != before || copy.seq != seq) {
            ++out->torn;
            continue;
        }
        if (previous && seq != previous + 1)
            out->gaps += seq - previous - 1;
        previous = seq;
        events[out->count++] = copy;
    }
}
#endif
