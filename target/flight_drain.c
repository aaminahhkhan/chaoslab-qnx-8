/* Tier-4 flight-recorder drain. Maps the supervisor's ring read/write (it only ever writes the
 * drain acknowledgement), waits for a trigger on a periodic pulse, then writes the frozen window
 * to a text dump. Because the ring lives in shared memory, the dump also works after the producer
 * has died. It runs at priority 10 and never touches Tier 1-3 state.
 *
 * flight_drain /shm-name out.txt [--slow-ms N] [--once] --meta k=v ...   (all seven meta keys required)
 */
#include <ctype.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include "flight_recorder.h"
#include "supervision.h"

enum { POLL_NS = 50000000, DRAIN_PRIORITY = 10, MAX_META = 16 };
static const char *const REQUIRED[] = { "build_id", "source_commit", "limits_sha256",
    "environment_sha256", "seed", "scenario", "tier_profile" };

typedef struct { char key[32]; char value[160]; } meta_t;

static int valid_token(const char *text)
{
    if (!*text)
        return 0;
    for (; *text; ++text)
        if (!isalnum((unsigned char)*text) && !strchr("._/:+-", *text))
            return 0;
    return 1;
}

static const char *meta_value(const meta_t *meta, int count, const char *key)
{
    for (int i = 0; i < count; ++i)
        if (strcmp(meta[i].key, key) == 0)
            return meta[i].value;
    return NULL;
}

static int write_dump(const char *path, const fr_ring_t *ring, const fr_slot_t *events,
                      const fr_snapshot_t *s, const meta_t *meta, int meta_count)
{
    char temp[512];
    if (snprintf(temp, sizeof temp, "%s.partial", path) >= (int)sizeof temp)
        return -1;
    FILE *file = fopen(temp, "wx");
    if (!file)
        return -1;
    fprintf(file, "# chaoslab flight dump\nversion=%u\n", ring->version);
    for (size_t i = 0; i < sizeof REQUIRED / sizeof *REQUIRED; ++i)
        fprintf(file, "%s=%s\n", REQUIRED[i], meta_value(meta, meta_count, REQUIRED[i]));
    fprintf(file, "cycles_per_sec=%llu\ncapacity=%u\ndesign_rate_hz=%u\nwindow_s=%d\n"
            "trigger_seq=%llu\nfrozen=%d\nlost_after_freeze=%llu\noverwritten=%llu\ntorn=%llu\n"
            "gaps=%llu\ncount=%llu\n--events--\nseq,cycles,mono_ns,type,tid,priority,peer,a,b\n",
            (unsigned long long)ring->cycles_per_sec, ring->capacity, ring->design_rate_hz, FR_WINDOW_S,
            (unsigned long long)s->trigger_seq, s->frozen, (unsigned long long)s->lost_after_freeze,
            (unsigned long long)s->overwritten, (unsigned long long)s->torn,
            (unsigned long long)s->gaps, (unsigned long long)s->count);
    for (uint64_t i = 0; i < s->count; ++i)
        fprintf(file, "%llu,%llu,%llu,%u,%u,%d,%d,%llu,%llu\n", (unsigned long long)events[i].seq,
                (unsigned long long)events[i].cycles, (unsigned long long)events[i].mono_ns,
                events[i].type, events[i].tid, events[i].priority, events[i].peer,
                (unsigned long long)events[i].a, (unsigned long long)events[i].b);
    if (fflush(file) != 0 || fsync(fileno(file)) != 0 || fclose(file) != 0) {
        unlink(temp);
        return -1;
    }
    return rename(temp, path);
}

int main(int argc, char **argv)
{
    if (argc < 3 || argv[1][0] != '/')
        return 2;
    meta_t meta[MAX_META];
    int meta_count = 0, once = 0;
    long slow_ms = 0;
    for (int i = 3; i < argc; ++i) {
        if (strcmp(argv[i], "--once") == 0) {
            once = 1;
        } else if (strcmp(argv[i], "--slow-ms") == 0 && i + 1 < argc) {
            char *tail;
            slow_ms = strtol(argv[++i], &tail, 10);
            if (*tail || slow_ms < 0 || slow_ms > 60000)
                return 2;
        } else if (strcmp(argv[i], "--meta") == 0 && i + 1 < argc && meta_count < MAX_META) {
            char *equals = strchr(argv[++i], '=');
            if (!equals || equals == argv[i] || (size_t)(equals - argv[i]) >= sizeof meta[0].key ||
                strlen(equals + 1) >= sizeof meta[0].value || !valid_token(equals + 1))
                return 2;
            snprintf(meta[meta_count].key, sizeof meta[0].key, "%.*s", (int)(equals - argv[i]), argv[i]);
            snprintf(meta[meta_count++].value, sizeof meta[0].value, "%s", equals + 1);
        } else {
            return 2;
        }
    }
    for (size_t i = 0; i < sizeof REQUIRED / sizeof *REQUIRED; ++i)
        if (!meta_value(meta, meta_count, REQUIRED[i])) {
            fprintf(stderr, "flight_drain: missing --meta %s\n", REQUIRED[i]);
            return 2;
        }
    if (configure_fifo("flight_drain", DRAIN_PRIORITY) != 0)
        return 1;
    const int channel = ChannelCreate(_NTO_CHF_PRIVATE);
    if (channel == -1 || supervision_periodic_timer(channel, DRAIN_PRIORITY, POLL_NS) == -1)
        return 1;
    fr_ring_t *ring = NULL;
    fr_slot_t *events = NULL;
    size_t mapped = 0;
    long countdown = -1;
    for (;;) {
        struct _pulse pulse;
        if (MsgReceivePulse(channel, &pulse, sizeof pulse, NULL) == -1) {
            if (errno == EINTR)
                continue;
            return 1;
        }
        if (!ring) {
            const int fd = shm_open(argv[1], O_RDWR, 0);
            struct stat info;
            if (fd == -1)
                continue;
            if (fstat(fd, &info) == 0 && (size_t)info.st_size >= sizeof(fr_ring_t)) {
                fr_ring_t *candidate = mmap(NULL, (size_t)info.st_size, PROT_READ | PROT_WRITE,
                                            MAP_SHARED, fd, 0);
                if (candidate != MAP_FAILED && candidate->magic == FR_MAGIC &&
                    candidate->version == FR_VERSION && candidate->capacity &&
                    !(candidate->capacity & (candidate->capacity - 1)) &&
                    (size_t)info.st_size >= fr_ring_bytes(candidate->capacity)) {
                    ring = candidate;
                    mapped = (size_t)info.st_size;
                    events = calloc(ring->capacity, sizeof *events);
                    if (!events)
                        return 1;
                    printf("DRAIN_READY capacity=%u mapped=%zu\n", ring->capacity, mapped);
                    fflush(stdout);
                }
            }
            close(fd);
            continue;
        }
        if (!atomic_load_explicit(&ring->frozen, memory_order_acquire) ||
            atomic_load_explicit(&ring->trigger_seq, memory_order_acquire) ==
            atomic_load_explicit(&ring->drained_seq, memory_order_acquire))
            continue;
        if (countdown < 0)
            countdown = slow_ms / (POLL_NS / 1000000);     /* deliberate slow consumer */
        if (countdown-- > 0)
            continue;
        fr_snapshot_t s;
        fr_snapshot(ring, events, &s);
        if (write_dump(argv[2], ring, events, &s, meta, meta_count) != 0) {
            perror("flight_drain: write_dump");
            return 1;
        }
        fr_mark_drained(ring);
        printf("DUMP_WRITTEN count=%llu trigger_seq=%llu torn=%llu gaps=%llu lost_after_freeze=%llu\n",
               (unsigned long long)s.count, (unsigned long long)s.trigger_seq, (unsigned long long)s.torn,
               (unsigned long long)s.gaps, (unsigned long long)s.lost_after_freeze);
        fflush(stdout);
        if (once)
            return 0;
        countdown = -1;
    }
}
