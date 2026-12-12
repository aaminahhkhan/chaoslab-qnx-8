/* Read-only configuration probe. The inputs to ClockPeriod are left null. */
#include <stdio.h>
#include <time.h>
#include <sys/neutrino.h>

int main(void)
{
    struct _clockperiod period;
    struct timespec resolution;
    if (ClockPeriod(CLOCK_MONOTONIC, NULL, &period, 0) == -1 ||
        clock_getres(CLOCK_MONOTONIC, &resolution) == -1) {
        perror("clock_info");
        return 1;
    }
    printf("QNX configured tick_ns=%lu\n", (unsigned long)period.nsec);
    printf("QNX monotonic reported resolution_ns=%llu\n",
           (unsigned long long)resolution.tv_sec * 1000000000ULL +
           (unsigned long long)resolution.tv_nsec);
    return 0;
}
