/* Guest unit tests for the flight recorder ring (run on the QNX guest). */
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
/* Test seam: observe the ring while a slot is half written. */
struct fr_ring;
static void (*g_mid_write)(void *ring, void *slot);
#define FR_TEST_AFTER_GEN_STORE(ring, slot) do { if (g_mid_write) g_mid_write((ring), (slot)); } while (0)
#include "flight_recorder.h"

static int checks, failed;
#define CHECK(cond) do { ++checks; if (!(cond)) { ++failed; \
    printf("FAIL line %d: %s\n", __LINE__, #cond); } } while (0)

static fr_ring_t *make(uint32_t capacity)
{
    fr_ring_t *ring = malloc(fr_ring_bytes(capacity));
    fr_init(ring, capacity, 1000000000ULL);
    return ring;
}

static void test_capacity_is_derived_from_time(void)
{
    CHECK(FR_CAPACITY >= 1000);
    CHECK((uint64_t)FR_CAPACITY >= (uint64_t)FR_WINDOW_S * FR_DESIGN_RATE_HZ);
    CHECK(FR_WINDOW_S >= 10);
    CHECK((FR_CAPACITY & (FR_CAPACITY - 1)) == 0);
}

static void test_wrap_keeps_a_contiguous_tail(void)
{
    const uint32_t cap = 64, total = 3 * 64 + 7;
    fr_ring_t *ring = make(cap);
    fr_slot_t *events = calloc(cap, sizeof *events);
    fr_snapshot_t s;
    for (uint32_t i = 1; i <= total; ++i)
        fr_record(ring, FR_TICK, 7, i, ~(uint64_t)i);
    fr_snapshot(ring, events, &s);
    CHECK(s.count == cap);
    CHECK(s.overwritten == total - cap);
    CHECK(s.lost_after_freeze == 0 && s.torn == 0 && s.gaps == 0);
    CHECK(events[0].seq == total - cap + 1);
    for (uint32_t i = 1; i < s.count; ++i)
        CHECK(events[i].seq == events[i - 1].seq + 1);
    CHECK(events[cap - 1].seq == total && events[cap - 1].a == total);
    free(events); free(ring);
}

static void test_events_carry_both_clocks(void)
{
    fr_ring_t *ring = make(16);
    fr_slot_t events[16] = {0};
    fr_snapshot_t s;
    for (int i = 0; i < 8; ++i)
        fr_record(ring, FR_HEARTBEAT, 11, i, 0);
    fr_snapshot(ring, events, &s);
    CHECK(s.count == 8);
    for (uint64_t i = 0; i < s.count; ++i) {
        CHECK(events[i].cycles != 0 && events[i].mono_ns != 0);
        CHECK(events[i].tid != 0 && events[i].priority != 0);
        CHECK(events[i].peer == 11 && events[i].type == FR_HEARTBEAT);
        if (i) {
            CHECK(events[i].cycles >= events[i - 1].cycles);
            CHECK(events[i].mono_ns >= events[i - 1].mono_ns);
        }
    }
    free(ring);
}

static void test_trigger_freezes_and_counts_loss(void)
{
    fr_ring_t *ring = make(32);
    fr_slot_t events[32] = {0};
    fr_snapshot_t s;
    for (int i = 0; i < 40; ++i)
        fr_record(ring, FR_TICK, 0, i, 0);
    fr_trigger(ring, FR_STOP, 3, 99, 0);
    for (int i = 0; i < 10; ++i)
        fr_record(ring, FR_TICK, 0, 1000 + i, 0);
    fr_snapshot(ring, events, &s);
    CHECK(s.frozen == 1);
    CHECK(s.lost_after_freeze == 10);
    CHECK(s.trigger_seq == 41);
    CHECK(s.count == 32 && events[31].type == FR_STOP && events[31].seq == 41);
    CHECK(events[31].a == 99);
    /* A drained trigger may re-arm; an undrained one may not. */
    CHECK(fr_rearm(ring) == -1);
    fr_mark_drained(ring);
    CHECK(fr_rearm(ring) == 0);
    fr_record(ring, FR_TICK, 0, 7, 0);
    fr_snapshot(ring, events, &s);
    CHECK(s.frozen == 0 && events[s.count - 1].a == 7);
    free(ring);
}

static void test_torn_and_stale_slots_are_reported(void)
{
    fr_ring_t *ring = make(16);
    fr_slot_t events[16] = {0};
    fr_snapshot_t s;
    for (int i = 0; i < 16; ++i)
        fr_record(ring, FR_TICK, 0, i, 0);
    atomic_store(&ring->slots[5].gen, atomic_load(&ring->slots[5].gen) | 1u);   /* mid-write */
    fr_snapshot(ring, events, &s);
    CHECK(s.torn == 1);
    CHECK(s.count == 15);
    CHECK(s.gaps == 1);
    for (uint64_t i = 0; i < s.count; ++i)
        CHECK(events[i].seq != 6);
    free(ring);
}

static void test_trigger_keeps_the_callers_clock_stamp(void)
{
    fr_ring_t *ring = make(16);
    fr_slot_t events[16] = {0};
    fr_snapshot_t s;
    fr_trigger_at(ring, FR_STOP, 5, 2, 3, 123456789ULL, 987654321ULL);
    fr_snapshot(ring, events, &s);
    CHECK(s.count == 1 && s.frozen == 1);
    CHECK(events[0].mono_ns == 123456789ULL && events[0].cycles == 987654321ULL);
    CHECK(events[0].seq == 1 && events[0].a == 2 && events[0].b == 3 && events[0].peer == 5);
    free(ring);
}

static fr_ring_t *shared;
static _Atomic int producing;
static void *producer(void *unused)
{
    (void)unused;
    for (uint64_t i = 1; i <= 400000; ++i)
        fr_record(shared, FR_TICK, 1, i, ~i);
    atomic_store(&producing, 0);
    return NULL;
}

static void test_concurrent_reader_never_accepts_torn_events(void)
{
    shared = make(256);
    fr_slot_t *events = calloc(256, sizeof *events);
    fr_snapshot_t s;
    pthread_t thread;
    atomic_store(&producing, 1);
    CHECK(pthread_create(&thread, NULL, producer, NULL) == 0);
    int snapshots = 0, bad = 0;
    while (atomic_load(&producing) || snapshots < 5) {
        fr_snapshot(shared, events, &s);
        ++snapshots;
        for (uint64_t i = 0; i < s.count; ++i) {
            if (events[i].b != ~events[i].a || events[i].a != events[i].seq)
                ++bad;
            if (i && events[i].seq <= events[i - 1].seq)
                ++bad;
        }
    }
    pthread_join(thread, NULL);
    CHECK(bad == 0);
    CHECK(snapshots > 1);
    free(events); free(shared);
}

static fr_snapshot_t g_mid_snapshot;
static void snapshot_mid_write(void *ring, void *slot)
{
    (void)slot;
    fr_slot_t events[4];
    fr_snapshot((const fr_ring_t *)ring, events, &g_mid_snapshot);
}

/* A slot that is being overwritten by a new lap is half written: the reader must count it as torn, not as overwritten. */
static void test_a_slot_being_rewritten_is_torn_not_overwritten(void)
{
    fr_ring_t *ring = make(4);
    for (int i = 0; i < 4; ++i)
        fr_record(ring, 1, 0, i, ~(uint64_t)i);
    g_mid_write = snapshot_mid_write;
    fr_record(ring, 1, 0, 4, ~(uint64_t)4);          /* the snapshot runs inside this call, after the first store to the slot */
    g_mid_write = NULL;
    CHECK(g_mid_snapshot.torn == 1);
    CHECK(g_mid_snapshot.overwritten == 0);
    CHECK(g_mid_snapshot.count == 3);                 /* the other three slots are intact */
    free(ring);
}

int main(void)
{
    test_capacity_is_derived_from_time();
    test_wrap_keeps_a_contiguous_tail();
    test_events_carry_both_clocks();
    test_trigger_freezes_and_counts_loss();
    test_torn_and_stale_slots_are_reported();
    test_trigger_keeps_the_callers_clock_stamp();
    test_concurrent_reader_never_accepts_torn_events();
    test_a_slot_being_rewritten_is_torn_not_overwritten();
    printf("FLIGHT_UNIT checks=%d failed=%d\n", checks, failed);
    return failed ? 1 : 0;
}
