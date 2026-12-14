/* beatgap.c - lost-heartbeat fault helper. Started with the feeder's pid. On SIGUSR1 it freezes the feeder for PAUSE_MS
 * (the gap between beats grows to between PAUSE_MS and 10 + PAUSE_MS ms), lets it run again, and KILL_AFTER_MS
 * after the fault kills it for real. A correct guard rides out the short gap and switches the heater off only after the
 * kill; an over-sensitive one switches it off during the gap. */
#include <errno.h>
#include <signal.h>
#include <stdlib.h>
#include <unistd.h>
#include "h2_common.h"
#include "../../target/strict_parse.h"

#define PAUSE_MS 18
#define KILL_AFTER_MS 300
static volatile sig_atomic_t go;
static void on_usr1(int sig) { (void)sig; go = 1; }

static void sleep_ms(long ms)
{
    struct timespec ts = { ms / 1000, (ms % 1000) * 1000000L };
    while (nanosleep(&ts, &ts) == -1 && errno == EINTR) {}
}

int main(int argc, char **argv)
{
    unsigned feeder = 0;
    if (argc != 2 || strict_parse_u32(argv[1], &feeder) != 0 || feeder < 2) { fprintf(stderr, "usage: beatgap <feeder pid>\n"); return 2; }
    if (h2_priority("beatgap", 57) != 0) return 1;
    struct sigaction sa = { .sa_handler = on_usr1 };
    if (sigemptyset(&sa.sa_mask) == -1 || sigaction(SIGUSR1, &sa, NULL) == -1) { perror("beatgap: sigaction"); return 1; }
    printf("BEATGAP_READY\n");
    fflush(stdout);
    while (!go) pause();
    if (kill((pid_t)feeder, SIGSTOP) == -1) { perror("beatgap: stop"); return 1; }
    sleep_ms(PAUSE_MS);
    if (kill((pid_t)feeder, SIGCONT) == -1) { perror("beatgap: cont"); return 1; }
    sleep_ms(KILL_AFTER_MS - PAUSE_MS);
    if (kill((pid_t)feeder, SIGKILL) == -1) { perror("beatgap: kill"); return 1; }
    printf("BEATGAP_DONE pause=%d ms kill_after=%d ms\n", PAUSE_MS, KILL_AFTER_MS);
    fflush(stdout);
    return 0;
}
