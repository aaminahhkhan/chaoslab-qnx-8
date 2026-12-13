/* Diagnostic probe (not a real-time path and not part of any verdict): prints three clocks of this machine a few seconds apart so the host can
 * compare their rates with its own clock. A wait between samples is the point of the probe, so it uses nanosleep and not a pulse timer. */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>

static uint64_t clock_ns(clockid_t id)
{
    struct timespec t;
    if (clock_gettime(id, &t) == -1) {
        perror("clock_compare: clock_gettime");
        exit(1);
    }
    return (uint64_t)t.tv_sec * 1000000000ULL + (uint64_t)t.tv_nsec;
}

static uint64_t cycles_to_ns(uint64_t cycles, uint64_t per_second)
{
    return (cycles / per_second) * 1000000000ULL + (cycles % per_second) * 1000000000ULL / per_second;
}

int main(int argc, char **argv)
{
    long samples = 6, gap_s = 4;
    char *end = NULL;
    if (argc == 3) {
        errno = 0;
        samples = strtol(argv[1], &end, 10);
        if (errno != 0 || *end != '\0' || samples < 3 || samples > 100) { fprintf(stderr, "clock_compare: bad sample count\n"); return 2; }
        gap_s = strtol(argv[2], &end, 10);
        if (errno != 0 || *end != '\0' || gap_s < 1 || gap_s > 60) { fprintf(stderr, "clock_compare: bad gap\n"); return 2; }
    } else if (argc != 1) {
        fprintf(stderr, "usage: clock_compare [samples gap_seconds]\n");
        return 2;
    }
    const uint64_t per_second = SYSPAGE_ENTRY(qtime)->cycles_per_sec;
    if (per_second == 0) { fprintf(stderr, "clock_compare: cycles_per_sec is 0\n"); return 1; }
    printf("cycles_per_sec=%llu\n", (unsigned long long)per_second);
    for (long i = 0; i < samples; i++) {
        const uint64_t cycles = ClockCycles();
        const uint64_t mono = clock_ns(CLOCK_MONOTONIC);
        const uint64_t real = clock_ns(CLOCK_REALTIME);
        if (printf("sample %ld mono_ns=%llu cycles_ns=%llu real_ns=%llu\n", i, (unsigned long long)mono,
                   (unsigned long long)cycles_to_ns(cycles, per_second), (unsigned long long)real) < 0 || fflush(stdout) != 0) {
            perror("clock_compare: output");
            return 1;
        }
        if (i + 1 < samples) {
            struct timespec wait = { .tv_sec = (time_t)gap_s, .tv_nsec = 0 };
            while (nanosleep(&wait, &wait) == -1) {
                if (errno != EINTR) { perror("clock_compare: nanosleep"); return 1; }
            }
        }
    }
    return 0;
}
