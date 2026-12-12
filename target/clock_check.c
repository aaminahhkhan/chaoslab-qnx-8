#include <stdio.h>
#include <stdint.h>
#include <time.h>
#include "chaos_proto.h"

#define N 1000000

int main(void)
{
    struct timespec resolution;

    if (clock_getres(CLOCK_MONOTONIC, &resolution) != 0) {
        perror("clock_getres");
        return 1;
    }

    uint64_t first = now_ns();
    uint64_t previous = first;
    uint64_t backwards = 0;
    uint64_t equal = 0;
    uint64_t smallest_step = UINT64_MAX;

    for (int i = 0; i < N; i++) {
        uint64_t current = now_ns();

        if (current < previous)
            backwards++;
        else if (current == previous)
            equal++;
        else if (current - previous < smallest_step)
            smallest_step = current - previous;

        previous = current;
    }

    double average_ns = (double)(previous - first) / N;

    printf("Clock: CLOCK_MONOTONIC\n");
    printf("Readings: %d\n", N);
    printf("Backwards: %llu\n", (unsigned long long)backwards);
    printf("Equal consecutive readings: %llu\n", (unsigned long long)equal);
    printf("Reported resolution: %lld ns\n",
           (long long)resolution.tv_sec * 1000000000LL +
           resolution.tv_nsec);
    printf("Smallest observed positive step: %llu ns\n",
           (unsigned long long)(smallest_step == UINT64_MAX ? 0 : smallest_step));
    printf("Average loop time per reading: %.2f ns\n", average_ns);

    return backwards == 0 ? 0 : 1;
}
