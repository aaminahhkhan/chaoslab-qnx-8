/* sensor_server.c - message-passing dependency: replies to every request with a reading.
 * Fault: SIGSTOP freezes it, so a client's MsgSend never returns; SIGKILL ends it, so MsgSend fails. */
#include <stdint.h>
#include <sys/dispatch.h>
#include "h2_common.h"

int main(void)
{
    if (h2_priority("sensor_server", H2_DEP_PRIORITY) != 0) return 1;
    name_attach_t *att = name_attach(NULL, H2_SERVER_NAME, 0);
    if (!att) { perror("sensor_server: name_attach"); return 1; }
    printf("SERVER_READY\n");
    fflush(stdout);
    uint64_t reading = 0;
    for (;;) {
        union { struct _pulse pulse; uint32_t request; } msg;
        const int rcvid = MsgReceive(att->chid, &msg, sizeof msg, NULL);
        if (rcvid == -1) continue;
        if (rcvid == 0) {
            if (msg.pulse.code == _PULSE_CODE_DISCONNECT && ConnectDetach(msg.pulse.scoid) == -1)
                perror("sensor_server: detach");
            continue;
        }
        ++reading;
        if (MsgReply(rcvid, 0, &reading, sizeof reading) == -1) perror("sensor_server: reply");
    }
}
