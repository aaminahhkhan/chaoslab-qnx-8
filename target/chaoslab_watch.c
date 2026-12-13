/* chaoslab_watch.c - level 0 (blackbox) adapter: timestamps the first change of something observable.
 *   chaoslab_watch process_exit <pid> <poll_us> <timeout_ms>
 *   chaoslab_watch file_change  <path> <poll_us> <timeout_ms>
 * Polls on a pulse-driven CLOCK_MONOTONIC timer (no sleep loop). Prints WATCH_ARMED once the baseline is taken, then at
 * the first change one CHAOSLAB_PROBE line (same format as chaoslab_probe.h) taken right after the change was seen.
 * The reported time therefore includes up to one poll period; ChaosLab adds poll_us to the upper bound.
 * If nothing changes within timeout_ms it exits 0 with no record, which ChaosLab reports as INCONCLUSIVE. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <signal.h>
#include <fcntl.h>
#include <unistd.h>
#include <limits.h>
#include <sys/stat.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>
#include "realtime.h"
#include "dual_clock.h"

static int gone(pid_t pid)
{
    char path[64];
    snprintf(path, sizeof path, "/proc/%d", (int)pid);
    struct stat st;
    return stat(path, &st) == -1 && errno == ENOENT;
}

static int parse_long(const char *text, long *out)
{
    if (!text || !*text) return -1;
    errno = 0;
    char *end = NULL;
    const long value = strtol(text, &end, 10);
    if (errno != 0 || *end != '\0') return -1;
    *out = value;
    return 0;
}

/* C-9: a pid argument must be a whole decimal number from 2 to INT_MAX; anything else is refused, never truncated or defaulted. */
static int parse_pid(const char *text, pid_t *out)
{
    if (!text || !*text || *text == '+' || *text == '-' || *text == ' ') return -1;
    errno = 0;
    char *end = NULL;
    const long value = strtol(text, &end, 10);
    if (errno != 0 || *end != '\0' || value < 2 || value > INT_MAX) return -1;
    *out = (pid_t)value;
    return 0;
}

int main(int argc, char **argv)
{
    if (argc != 5) { fprintf(stderr, "usage: chaoslab_watch process_exit|file_change <pid|path> <poll_us> <timeout_ms>\n"); return 2; }
    int is_exit = !strcmp(argv[1], "process_exit");
    if (!is_exit && strcmp(argv[1], "file_change")) { fprintf(stderr, "chaoslab_watch: bad observable\n"); return 2; }
    long poll_us = 0, timeout_ms = 0;
    if (parse_long(argv[3], &poll_us) != 0 || parse_long(argv[4], &timeout_ms) != 0) { fprintf(stderr, "chaoslab_watch: bad poll or timeout\n"); return 2; }
    pid_t pid = 0;
    if (is_exit && parse_pid(argv[2], &pid) != 0) { fprintf(stderr, "chaoslab_watch: bad pid\n"); return 2; }
    if (poll_us < 100 || timeout_ms < 1) { fprintf(stderr, "chaoslab_watch: bad poll or timeout\n"); return 2; }
    if (configure_fifo("chaoslab_watch", 50) != 0) return 1;

    struct stat base;
    memset(&base, 0, sizeof base);
    int have_base = !is_exit && stat(argv[2], &base) == 0;
    if (is_exit && gone(pid)) { fprintf(stderr, "chaoslab_watch: subject already gone\n"); return 1; }

    int chid = ChannelCreate(0);
    int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, SIGEV_PULSE_PRIO_INHERIT, 1, 0);
    timer_t timer;
    if (chid == -1 || coid == -1 || timer_create(CLOCK_MONOTONIC, &ev, &timer) == -1) { perror("chaoslab_watch: timer"); return 1; }
    struct itimerspec period = { .it_value = { 0, 1000 * poll_us }, .it_interval = { 0, 1000 * poll_us } };
    if (poll_us >= 1000000) { period.it_value.tv_sec = poll_us / 1000000; period.it_value.tv_nsec = (poll_us % 1000000) * 1000;
                              period.it_interval = period.it_value; }
    if (timer_settime(timer, 0, &period, NULL) == -1) { perror("chaoslab_watch: settime"); return 1; }
    printf("WATCH_ARMED\n");
    fflush(stdout);

    uint64_t limit = now_ns() + (uint64_t)timeout_ms * 1000000ull;
    struct _pulse pulse;
    while (now_ns() < limit) {
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) == -1) continue;
        int changed;
        if (is_exit) {
            changed = gone(pid);
        } else {
            struct stat now;
            int ok = stat(argv[2], &now) == 0;
            changed = ok != have_base || (ok && (now.st_mtime != base.st_mtime || now.st_size != base.st_size ||
                                                 now.st_mtim.tv_nsec != base.st_mtim.tv_nsec));
        }
        if (changed) {
            clock_stamp_t s = sample_clocks();
            printf("CHAOSLAB_PROBE hz=%llu before=%llu cycles=%llu after=%llu\n",
                   (unsigned long long)cycle_frequency(), (unsigned long long)s.before,
                   (unsigned long long)s.cycles, (unsigned long long)s.after);
            fflush(stdout);
            return 0;
        }
    }
    return 0;
}
