/* Dedicated clock observer for QEMU's local UDP forwarding fixture. */
#include <ctype.h>
#include <errno.h>
#include <netinet/in.h>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <sys/neutrino.h>
#include <sys/socket.h>
#include <sys/syspage.h>
#include <unistd.h>
#include "chaos_proto.h"

enum { CLOCK_BURST_PORT = 40256, CLOCK_BURST_PRIORITY = 51 };

int main(void)
{
    struct sched_param priority = { .sched_priority = CLOCK_BURST_PRIORITY };
    int rc = pthread_setschedparam(pthread_self(), SCHED_FIFO, &priority);
    int policy = 0;
    if (rc == 0)
        rc = pthread_getschedparam(pthread_self(), &policy, &priority);
    if (rc != 0 || policy != SCHED_FIFO || priority.sched_priority != CLOCK_BURST_PRIORITY) {
        fprintf(stderr, "clock burst: scheduling denied or mismatched (%d,%d,%d)\n",
                rc, policy, priority.sched_priority);
        return 1;
    }
    const unsigned long long frequency = SYSPAGE_ENTRY(qtime)->cycles_per_sec;
    int fd = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in local = {
        .sin_family = AF_INET, .sin_port = htons(CLOCK_BURST_PORT),
        .sin_addr.s_addr = htonl(INADDR_ANY),
    };
    if (fd == -1 || bind(fd, (const struct sockaddr *)&local, sizeof local) == -1) {
        perror("clock burst: socket/bind");
        return 1;
    }
    printf("READY policy=FIFO priority=%d cycles_per_sec=%llu\n",
           priority.sched_priority, frequency);
    fflush(stdout);

    uint64_t until = now_ns() + 20000000000ULL;
    struct pollfd socket_ready = { .fd = fd, .events = POLLIN };
    while (now_ns() < until) {
        rc = poll(&socket_ready, 1, 100);
        if (rc == 0 || (rc == -1 && errno == EINTR))
            continue;
        if (rc == -1 || !(socket_ready.revents & POLLIN))
            return 1;
        char request[24];
        struct sockaddr_in peer;
        socklen_t length = sizeof peer;
        ssize_t size = recvfrom(fd, request, sizeof request, 0, (struct sockaddr *)&peer, &length);
        if (size < 1 || size >= (ssize_t)sizeof request)
            continue;
        ssize_t i = 0;
        while (i < size && isdigit((unsigned char)request[i]))
            ++i;
        if (i != size)
            continue;
        unsigned long long before = now_ns();
        unsigned long long cycles = ClockCycles();
        unsigned long long after = now_ns();
        char reply[128];
        int count = snprintf(reply, sizeof reply, "%.*s %llu %llu %llu %llu",
                             (int)size, request, before, cycles, after, frequency);
        if (count < 0 || count >= (int)sizeof reply ||
            sendto(fd, reply, count, 0, (struct sockaddr *)&peer, length) != count)
            return 1;
    }
    return close(fd) != 0;
}
