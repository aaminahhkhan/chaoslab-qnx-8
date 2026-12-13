/* Prints MsgReceive() return values (rcvid_t is 64-bit in QNX 8.0) so a 32-bit truncation can be judged from data.
 * Sends N messages from a second thread; reports the largest rcvid seen and whether any exceeds INT32_MAX. */
#include <errno.h>
#include <inttypes.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <sys/neutrino.h>

static int chid;

static void *client(void *arg)
{
    (void)arg;
    const int coid = ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid == -1)
        return NULL;
    for (int i = 0; i < 2000; ++i) {
        char reply = 0;
        if (MsgSend(coid, "x", 1, &reply, 1) == -1)
            break;
    }
    ConnectDetach(coid);
    return NULL;
}

int main(void)
{
    chid = ChannelCreate(0);
    if (chid == -1)
        return 2;
    pthread_t thread;
    if (pthread_create(&thread, NULL, client, NULL) != 0)
        return 2;
    rcvid_t largest = 0, smallest = INT64_MAX;
    int received = 0, above_int32 = 0, truncated_ok = 0, truncated_failed = 0, first_errno = 0;
    while (received < 2000) {
        char buffer[8];
        const rcvid_t rcvid = MsgReceive(chid, buffer, sizeof buffer, NULL);
        if (rcvid == -1)
            return 3;
        if (rcvid > largest)
            largest = rcvid;
        if (rcvid < smallest)
            smallest = rcvid;
        if (rcvid > INT32_MAX || rcvid < INT32_MIN)
            ++above_int32;
        ++received;
        /* Reply through a 32-bit variable, as the code under audit does (int rcvid = MsgReceive(...)). */
        const int narrowed = (int)rcvid;
        if (MsgReply(narrowed, 0, "y", 1) == -1) {
            if (!first_errno)
                first_errno = errno;
            ++truncated_failed;
            MsgReply(rcvid, 0, "y", 1); /* release the client with the full value so the probe finishes */
        } else {
            ++truncated_ok;
        }
    }
    pthread_join(thread, NULL);
    printf("RCVID_PROBE received=%d smallest=%" PRId64 " largest=%" PRId64 " outside_int32=%d sizeof_rcvid_t=%zu "
           "narrowed_reply_ok=%d narrowed_reply_failed=%d first_errno=%d\n", received, (int64_t)smallest, (int64_t)largest,
           above_int32, sizeof(rcvid_t), truncated_ok, truncated_failed, first_errno);
    return 0;
}
