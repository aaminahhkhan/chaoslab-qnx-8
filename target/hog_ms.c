/*
 * ChaosLab CPU load generator for QNX 8.0.
 *
 * Usage:
 *   hog_ms PRIORITY DURATION_MS [START_NS [D1_WORKER_ID]]
 *
 * Runs a busy loop using SCHED_FIFO at the requested priority.
 * The program exits automatically after DURATION_MS.
 *
 * For initial testing, use priority 10.
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <pthread.h>
#include <sched.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include "chaos_proto.h"
#include "trial_deadline.h"

int main(int argc, char **argv)
{
    if (argc != 3 && argc != 4 && argc != 5) {
        fprintf(stderr, "Usage: hog_ms PRIORITY DURATION_MS [START_NS [D1_WORKER_ID]]\n");
        return 2;
    }

    char *end1 = NULL;
    char *end2 = NULL;

    long priority = strtol(argv[1], &end1, 10);
    long duration = strtol(argv[2], &end2, 10);

    if (*end1 || *end2 ||
        priority < 1 || priority > 49 ||
        duration < 1 || duration > 1000) {
        fprintf(stderr,
                "Use priority 1-49 and duration 1-1000 ms\n");
        return 2;
    }

    struct sched_param sp = {0};
    sp.sched_priority = (int)priority;

    int rc = pthread_setschedparam(
        pthread_self(), SCHED_FIFO, &sp
    );

    if (rc != 0) {
        fprintf(stderr,
                "ERROR: Cannot set SCHED_FIFO priority (code %d)\n",
                rc);
        return 1;
    }

    printf("ChaosLab hog started: priority=%ld duration=%ldms\n",
           priority, duration);
    fflush(stdout);

    int ready_coid = -1;
    int worker = 0;
    if (argc == 5) {
        if (argv[4][0] < '1' || argv[4][0] > '2' || argv[4][1] != '\0')
            return 2;
        worker = argv[4][0] - '0';
        ready_coid = name_open("chaos_d1_reference", 0);
        if (ready_coid == -1) {
            perror("hog_ms: calibration gate");
            return 1;
        }
    }

    if (argc >= 4) {
        rc = wait_for_trial_deadline(argv[3], 0);
        if (rc != 0) {
            fprintf(stderr, "hog_ms: start deadline error %d\n", rc);
            return 1;
        }
    }
    uint64_t start = now_ns();
    if (ready_coid != -1 && MsgSendPulse(ready_coid, 55, _PULSE_CODE_MINAVAIL, worker) == -1) {
        perror("hog_ms: start notification");
        return 1;
    }
    uint64_t end = start + (uint64_t)duration * 1000000ULL;

    volatile uint64_t counter = 0;

    while (now_ns() < end) {
        counter++;
    }

    uint64_t finished = now_ns();
    if (ready_coid != -1)
        name_close(ready_coid);
    printf("Load interval: start_ns=%llu end_ns=%llu\n",
           (unsigned long long)start, (unsigned long long)finished);
    double elapsed = (finished - start) / 1000000000.0;

    printf("ChaosLab hog finished\n");
    printf("Elapsed: %.3f seconds\n", elapsed);
    printf("Iterations: %llu\n",
           (unsigned long long)counter);

    return 0;
}
