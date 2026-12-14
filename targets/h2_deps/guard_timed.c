/* guard_timed.c - heater guard that decides staleness by TIME on a chosen clock, not by counting polls.
 * Every 5 ms (explicit pulse priority 58) it reads the beat; when the beat changes it notes the time on GUARD_CLOCK;
 * when that time is STALE_MS or more in the past it switches the heater off (once) and fires the ChaosLab probe.
 *   clock-step target: planted bug -DGUARD_CLOCK=CLOCK_REALTIME (a wall-clock step back hides the stale feeder),
 *                      candidate   -DGUARD_CLOCK=CLOCK_MONOTONIC.
 *   lost-beat target:  planted bug -DSTALE_MS=12 (trips on one late beat), candidate -DSTALE_MS=25. */
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <fcntl.h>
#include <unistd.h>
#include "chaoslab_probe.h"
#include "h2_common.h"

#if !defined(GUARD_CLOCK) || !defined(STALE_MS)
#error "GUARD_CLOCK and STALE_MS are required"
#endif
#ifndef H2_SHMEM_FILES
#error "build with -DH2_SHMEM_FILES (files off the disk)"
#endif

static int64_t clock_ns(void)
{
    struct timespec ts;
    if (clock_gettime(GUARD_CLOCK, &ts) == -1) return INT64_MIN;
    return (int64_t)ts.tv_sec * 1000000000ll + ts.tv_nsec;
}

static void heater_off(void)
{
    int fd = open(H2_SAFE_FILE, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd >= 0) {
        if (write(fd, "HEATER_OFF\n", 11) != 11) perror("guard: safe file");
        close(fd);
    }
}

int main(void)
{
    if (h2_priority("guard", 58) != 0) return 1;
    const int fd = open(H2_BEAT_FILE, O_RDONLY);
    const int chid = h2_periodic(5000000L, 58);
    if (fd < 0 || chid < 0) { perror("guard: setup"); return 1; }
    printf("GUARD_READY\n");
    fflush(stdout);
    char last[32] = "", now[32];
    int64_t changed_at = clock_ns();
    int tripped = 0;
    struct _pulse pulse;
    for (;;) {
        if (MsgReceivePulse(chid, &pulse, sizeof pulse, NULL) < 0) continue;
        ssize_t n = pread(fd, now, sizeof now - 1, 0);
        if (n < 0) n = 0;
        now[n] = 0;
        const int64_t t = clock_ns();
        if (t == INT64_MIN) continue;
        if (n > 0 && strcmp(now, last) != 0) { strcpy(last, now); changed_at = t; continue; }
        if (!tripped && t - changed_at >= (int64_t)STALE_MS * 1000000ll) {
            tripped = 1;
            heater_off();
            chaoslab_probe_safe_state();
            printf("HEATER_OFF\n");
            fflush(stdout);
        }
    }
}
