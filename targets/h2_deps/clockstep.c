/* clockstep.c - clock-step fault helper. Started with the feeder's pid. On SIGUSR1 it steps the wall clock
 * (CLOCK_REALTIME) back by STEP_S seconds and kills the feeder at the same moment; HOLD_MS later it steps the wall clock
 * forward by the same amount, so the guest's clock ends where it would have been. CLOCK_MONOTONIC is never touched. */
#include <errno.h>
#include <signal.h>
#include <stdlib.h>
#include <unistd.h>
#include "h2_common.h"
#include "../../target/strict_parse.h"

#define STEP_S 10
#define HOLD_MS 200
static volatile sig_atomic_t go;
static void on_usr1(int sig) { (void)sig; go = 1; }

static int shift_wall(int seconds)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_REALTIME, &ts) == -1) return -1;
    ts.tv_sec += seconds;
    return clock_settime(CLOCK_REALTIME, &ts);
}

int main(int argc, char **argv)
{
    unsigned feeder = 0;
    if (argc != 2 || strict_parse_u32(argv[1], &feeder) != 0 || feeder < 2) { fprintf(stderr, "usage: clockstep <feeder pid>\n"); return 2; }
    if (h2_priority("clockstep", 57) != 0) return 1;
    struct sigaction sa = { .sa_handler = on_usr1 };
    if (sigemptyset(&sa.sa_mask) == -1 || sigaction(SIGUSR1, &sa, NULL) == -1) { perror("clockstep: sigaction"); return 1; }
    printf("CLOCKSTEP_READY\n");
    fflush(stdout);
    while (!go) pause();
    if (shift_wall(-STEP_S) == -1) { perror("clockstep: step back"); return 1; }
    if (kill((pid_t)feeder, SIGKILL) == -1) perror("clockstep: kill feeder");
    struct timespec hold = { 0, HOLD_MS * 1000000L };
    while (nanosleep(&hold, &hold) == -1 && errno == EINTR) {}
    if (shift_wall(STEP_S) == -1) { perror("clockstep: step forward"); return 1; }
    printf("CLOCKSTEP_DONE back=%d s hold=%d ms\n", STEP_S, HOLD_MS);
    fflush(stdout);
    return 0;
}
