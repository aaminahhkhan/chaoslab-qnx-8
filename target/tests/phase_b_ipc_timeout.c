/* Verify kernel timeout return and elapsed time separately for SEND and REPLY. */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/neutrino.h>
#include "realtime.h"

static pthread_barrier_t ready;
static int channel;
static int take_message;
static int received;

static void *server(void *unused)
{
    (void)unused;
    if (configure_fifo("timeout-server", 45) != 0)
        return (void *)1;
    deadline_pulse_t pulse;
    if (deadline_pulse_open(&pulse) != 0)
        return (void *)1;
    pthread_barrier_wait(&ready);
    if (take_message) {
        uint32_t data;
        uint64_t deadline = now_ns() + 50000000;
        if (TimerTimeout(CLOCK_MONOTONIC, TIMER_ABSTIME | _NTO_TIMEOUT_RECEIVE,
                         NULL, &deadline, NULL) == -1)
            return (void *)1;
        received = MsgReceive(channel, &data, sizeof data, NULL) > 0;
    }
    int rc = wait_for_pulse_deadline(&pulse, now_ns() + 30000000);
    deadline_pulse_close(&pulse);
    return rc ? (void *)1 : NULL;
}

int main(int argc, char **argv)
{
    if (argc != 2 || (strcmp(argv[1], "send") && strcmp(argv[1], "reply")))
        return 2;
    take_message = strcmp(argv[1], "reply") == 0;
    if (configure_fifo("timeout-client", 46) != 0)
        return 1;
    channel = ChannelCreate(_NTO_CHF_PRIVATE | _NTO_CHF_FIXED_PRIORITY);
    if (channel == -1)
        return 1;
    int coid = ConnectAttach(0, 0, channel, _NTO_SIDE_CHANNEL, 0);
    pthread_t thread;
    if (coid == -1 || pthread_barrier_init(&ready, NULL, 2) != 0 ||
        pthread_create(&thread, NULL, server, NULL) != 0)
        return 1;
    pthread_barrier_wait(&ready);
    uint32_t data = 123;
    uint64_t start = now_ns();
    int rc = send_with_timeout(coid, &data, sizeof data, NULL, 0, COMMAND_IPC_BUDGET_NS);
    int error = errno;
    uint64_t elapsed = now_ns() - start;
    void *server_status;
    if (pthread_join(thread, &server_status) != 0)
        return 1;
    printf("state=%s rc=%d errno=%d expected_errno=%d elapsed_ns=%llu received=%d\n",
           argv[1], rc, error, ETIMEDOUT, (unsigned long long)elapsed, received);
    return rc == -1 && error == ETIMEDOUT && received == take_message &&
           elapsed <= 50000000 && server_status == NULL ? 0 : 1;
}
