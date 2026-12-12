/*
 * ChaosLab CPU-load experiment marker.
 *
 * Usage:
 *   load_marker start
 *   load_marker end
 *
 * Uses existing MSG_MARKER protocol.
 * No navigation fault is injected.
 */

#include <stdio.h>
#include <string.h>
#include <stdint.h>
#include <pthread.h>
#include <sched.h>
#include <sys/neutrino.h>
#include <sys/dispatch.h>
#include "realtime.h"

#define LOAD_START_ID 101u
#define LOAD_END_ID   102u

int main(int argc, char **argv)
{
    if (argc != 2 ||
        (strcmp(argv[1], "start") && strcmp(argv[1], "end"))) {
        fprintf(stderr, "Usage: load_marker start|end\n");
        return 2;
    }

    if (configure_fifo("load_marker", 55) != 0)
        return 1;

    int coid = name_open(MOTOR_NAME, 0);

    if (coid == -1) {
        perror("load_marker: name_open");
        return 1;
    }

    marker_msg_t msg = {0};
    reply_t reply = {0};

    msg.type = MSG_MARKER;
    msg.fault_id = !strcmp(argv[1], "start")
        ? LOAD_START_ID : LOAD_END_ID;
    msg.fault_type = 0;
    msg.t_fault_ns = now_ns();

    int rc = send_with_timeout(
        coid, &msg, sizeof msg,
        &reply, sizeof reply, COMMAND_IPC_BUDGET_NS
    );

    if (rc == -1) {
        perror("load_marker: MsgSend");
        name_close(coid);
        return 1;
    }

    printf(
        "LOAD_%s recorded: id=%u t_ns=%llu\n",
        !strcmp(argv[1], "start") ? "START" : "END",
        msg.fault_id,
        (unsigned long long)msg.t_fault_ns
    );

    name_close(coid);

    return reply.status == 0 ? 0 : 1;
}
