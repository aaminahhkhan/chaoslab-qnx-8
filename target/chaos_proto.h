/* chaos_proto.h - shared definitions for ChaosLab (QNX 8.0)
 * All timestamps in the project come from now_ns() (CLOCK_MONOTONIC, nanoseconds). */
#ifndef CHAOS_PROTO_H
#define CHAOS_PROTO_H

#include <stdint.h>
#include <time.h>

#ifndef MOTOR_NAME
#define MOTOR_NAME   "chaos_motor"
#endif

/* Message types. Kept above 0x1FF so they never clash with QNX's own I/O messages. */
#define MSG_CMD       0x4001u   /* nav -> motor: drive command            */
#define MSG_MARKER    0x4002u   /* inject -> motor: "a fault happened at t0" */
#define MSG_DUMP      0x4003u   /* write the log file to /tmp/motor.csv    */
#define MSG_SHUTDOWN  0x4004u   /* write the log file and exit             */

#define FAULT_KILL    1u
#define FAULT_FREEZE  2u

typedef struct {
    uint32_t type;          /* MSG_CMD */
    uint32_t seq;
    int32_t  speed_mm_s;
    uint32_t pad;
    uint64_t t_send_ns;
} cmd_msg_t;

typedef struct {
    uint32_t type;          /* MSG_MARKER */
    uint32_t fault_id;
    uint32_t fault_type;
    uint32_t pad;
    uint64_t t_fault_ns;    /* time taken immediately before the fault was applied */
} marker_msg_t;

typedef struct {
    uint32_t type;          /* MSG_DUMP or MSG_SHUTDOWN */
    uint32_t pad;
} ctl_msg_t;

typedef struct {
    uint32_t status;        /* 0 = ok */
    uint32_t value;
} reply_t;

/* Catch accidental layout changes at compile time. */
_Static_assert(sizeof(cmd_msg_t)    == 24, "cmd_msg_t size");
_Static_assert(sizeof(marker_msg_t) == 24, "marker_msg_t size");
_Static_assert(sizeof(ctl_msg_t)    == 8,  "ctl_msg_t size");
_Static_assert(sizeof(reply_t)      == 8,  "reply_t size");

static inline uint64_t now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
}

#endif
