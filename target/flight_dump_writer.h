/* Shared by the Tier-4 drain and the /dev/chaoslab resource manager: one dump format. */
#ifndef CHAOSLAB_FLIGHT_DUMP_WRITER_H
#define CHAOSLAB_FLIGHT_DUMP_WRITER_H
#include <ctype.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>
#include "flight_recorder.h"

enum { MAX_META = 16 };
static const char *const REQUIRED[] = { "build_id", "source_commit", "limits_sha256",
    "environment_sha256", "seed", "scenario", "tier_profile" };

typedef struct { char key[32]; char value[160]; } meta_t;

static inline int valid_token(const char *text)
{
    if (!*text)
        return 0;
    for (; *text; ++text)
        if (!isalnum((unsigned char)*text) && !strchr("._/:+-", *text))
            return 0;
    return 1;
}

static inline const char *meta_value(const meta_t *meta, int count, const char *key)
{
    for (int i = 0; i < count; ++i)
        if (strcmp(meta[i].key, key) == 0)
            return meta[i].value;
    return NULL;
}

static inline int write_dump(const char *path, const fr_ring_t *ring, const fr_slot_t *events,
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

#endif
