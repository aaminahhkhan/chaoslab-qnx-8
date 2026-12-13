/* Diagnostic probe (no verdict): compare the QNX clocks with the PC's real-time-clock chip, which has its own crystal and does not depend on the laptop.
 * Reads the CMOS seconds register (ports 0x70/0x71) in a polling loop and records the QNX monotonic time at every change of the seconds value.
 * A short sleep between reads is the point of the probe (it is not a real-time path). x86 only; other architectures print a message and exit 2. */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <time.h>
#ifdef __X86_64__
#include <hw/inout.h>
#include <sys/mman.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>

static uint64_t ns_of(clockid_t id)
{
    struct timespec t;
    if (clock_gettime(id, &t) == -1) { perror("rtc_rate_probe: clock_gettime"); exit(1); }
    return (uint64_t)t.tv_sec * 1000000000ULL + (uint64_t)t.tv_nsec;
}

static uintptr_t port;

static int cmos(int reg)
{
    out8(port, (uint8_t)reg);
    return in8(port + 1);
}

static int seconds_now(int binary)
{
    for (int tries = 0; tries < 1000; tries++) {          /* wait until the chip is not updating (bit 7 of register 0x0A) */
        if ((cmos(0x0A) & 0x80) == 0) {
            int s = cmos(0x00);
            if ((cmos(0x0A) & 0x80) == 0) return binary ? s : (s & 0x0F) + 10 * (s >> 4);
        }
    }
    return -1;
}

int main(int argc, char **argv)
{
    long want = 120;
    if (argc == 2) {
        char *end = NULL;
        errno = 0;
        want = strtol(argv[1], &end, 10);
        if (errno != 0 || *end != '\0' || want < 30 || want > 600) { fprintf(stderr, "bad seconds\n"); return 2; }
    } else if (argc != 1) { fprintf(stderr, "usage: rtc_rate_probe [seconds]\n"); return 2; }
    if (ThreadCtl(_NTO_TCTL_IO, 0) == -1) { perror("rtc_rate_probe: ThreadCtl(IO)"); return 1; }
    port = mmap_device_io(2, 0x70);
    if (port == (uintptr_t)MAP_FAILED) { perror("rtc_rate_probe: mmap_device_io"); return 1; }
    const int binary = (cmos(0x0B) & 0x04) != 0;
    const double per_s = (double)SYSPAGE_ENTRY(qtime)->cycles_per_sec;
    int last = seconds_now(binary);
    if (last < 0) { fprintf(stderr, "rtc_rate_probe: the clock chip never settled\n"); return 1; }
    long edges = 0, skipped = 0;
    uint64_t first_mono = 0, first_cyc = 0, last_mono = 0, last_cyc = 0;
    const struct timespec nap = { 0, 300000 };
    while (edges < want) {
        const uint64_t c = ClockCycles();
        const uint64_t m = ns_of(CLOCK_MONOTONIC);
        const int s = seconds_now(binary);
        if (s < 0) { fprintf(stderr, "rtc_rate_probe: the clock chip stopped answering\n"); return 1; }
        if (s != last) {
            if (s != (last + 1) % 60) skipped++;
            last = s;
            if (edges == 0) { first_mono = m; first_cyc = c; }
            last_mono = m; last_cyc = c;
            edges++;
        }
        nanosleep(&nap, NULL);
    }
    const double rtc_s = (double)(edges - 1);
    const double mono_s = (double)(last_mono - first_mono) / 1e9;
    const double cyc_s = (double)(last_cyc - first_cyc) / per_s;
    printf("rtc_edges=%ld skipped_edges=%ld rtc_binary=%d cycles_per_sec=%.0f\n", edges, skipped, binary, per_s);
    printf("rtc_elapsed_s=%.0f mono_elapsed_s=%.6f cycles_elapsed_s=%.6f\n", rtc_s, mono_s, cyc_s);
    printf("rate_mono_over_rtc=%.6f rate_cycles_over_rtc=%.6f\n", mono_s / rtc_s, cyc_s / rtc_s);
    return skipped == 0 ? 0 : 3;
}
#else
int main(void) { fprintf(stderr, "rtc_rate_probe: x86 only\n"); return 2; }
#endif
