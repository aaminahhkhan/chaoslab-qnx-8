/*
 * ChaosLab D1: independent QNX timing reference.
 *
 * Server receives a marker from a client, waits for a requested
 * delay, records the actual stop timestamp, and saves a CSV.
 *
 * This tests target-side clock, QNX messaging, logging and analysis.
 * It does not establish hardware timing guarantees.
 */

#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include <string.h>
#include <errno.h>
#include <time.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include "chaos_proto.h"

#define D1_NAME "chaos_d1_reference"
#define D1_LOG "/tmp/chaos_d1.csv"

static void usage(void)
{
    fprintf(stderr,
        "Usage: d1_reference server DELAY_MS | mark | dump\n");
}

static int server(unsigned delay_ms)
{
    name_attach_t *att = name_attach(NULL, D1_NAME, 0);
    if (!att) {
        perror("D1 name_attach");
        return 1;
    }

    printf("D1 server ready, requested delay=%u ms\n", delay_ms);
    fflush(stdout);

    uint64_t marker_t0 = 0;
    uint64_t marker_rx = 0;
    uint64_t stop_t = 0;
    int measured = 0;

    for (;;) {
        union {
            uint32_t type;
            struct _pulse pulse;
            marker_msg_t marker;
            ctl_msg_t control;
        } msg;

        int rcvid = MsgReceive(att->chid, &msg, sizeof(msg), NULL);

        if (rcvid == -1) {
            if (errno == EINTR) continue;
            perror("D1 MsgReceive");
            break;
        }

        if (rcvid == 0) {
            if (msg.pulse.code == _PULSE_CODE_DISCONNECT)
                ConnectDetach(msg.pulse.scoid);
            continue;
        }

        reply_t reply = {0, 0};

        if (msg.type == MSG_MARKER) {
            marker_rx = now_ns();
            marker_t0 = msg.marker.t_fault_ns;

            struct timespec requested = {
                .tv_sec = delay_ms / 1000,
                .tv_nsec = (long)(delay_ms % 1000) * 1000000L
            };

            struct timespec remaining;

            while (nanosleep(&requested, &remaining) == -1) {
                if (errno != EINTR) {
                    perror("D1 nanosleep");
                    reply.status = 1;
                    break;
                }
                requested = remaining;
            }

            stop_t = now_ns();
            measured = (reply.status == 0);

            MsgReply(rcvid, EOK, &reply, sizeof(reply));
        }
        else if (msg.type == MSG_DUMP) {
            FILE *f = fopen(D1_LOG, "w");

            if (!f || !measured) {
                reply.status = 1;
            } else {
                fprintf(f, "t_ns,event,a,b\n");
                fprintf(f, "%llu,MARKER,1,%llu\n",
                    (unsigned long long)marker_rx,
                    (unsigned long long)marker_t0);
                fprintf(f, "%llu,STOP,1,0\n",
                    (unsigned long long)stop_t);
                fclose(f);
            }

            if (f && !measured) fclose(f);

            MsgReply(rcvid, EOK, &reply, sizeof(reply));
        }
        else if (msg.type == MSG_SHUTDOWN) {
            MsgReply(rcvid, EOK, &reply, sizeof(reply));
            break;
        }
        else {
            reply.status = 1;
            MsgReply(rcvid, EOK, &reply, sizeof(reply));
        }
    }

    name_detach(att, 0);
    return 0;
}

static int client(uint32_t type)
{
    int coid = name_open(D1_NAME, 0);

    if (coid == -1) {
        perror("D1 name_open");
        return 1;
    }

    reply_t reply = {0, 0};
    int rc;

    if (type == MSG_MARKER) {
        marker_msg_t msg = {0};
        msg.type = MSG_MARKER;
        msg.fault_id = 1;
        msg.t_fault_ns = now_ns();

        rc = MsgSend(coid, &msg, sizeof(msg),
                     &reply, sizeof(reply));
    } else {
        ctl_msg_t msg = {0};
        msg.type = type;

        rc = MsgSend(coid, &msg, sizeof(msg),
                     &reply, sizeof(reply));
    }

    name_close(coid);

    if (rc == -1 || reply.status != 0) {
        fprintf(stderr, "D1 operation failed\n");
        return 1;
    }

    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 2) {
        usage();
        return 2;
    }

    if (strcmp(argv[1], "server") == 0) {
        if (argc != 3) {
            usage();
            return 2;
        }

        char *end = NULL;
        unsigned long delay = strtoul(argv[2], &end, 10);

        if (!end || *end || delay == 0 || delay > 1000) {
            fprintf(stderr, "Invalid delay\n");
            return 2;
        }

        return server((unsigned)delay);
    }

    if (strcmp(argv[1], "mark") == 0)
        return client(MSG_MARKER);

    if (strcmp(argv[1], "dump") == 0)
        return client(MSG_DUMP);

    if (strcmp(argv[1], "shutdown") == 0)
        return client(MSG_SHUTDOWN);

    usage();
    return 2;
}
