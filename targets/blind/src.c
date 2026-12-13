/* Command source: writes 8-byte frames (u32 seq, i32 val) to a FIFO.
 * usage: blind_src <fifo> <period_ms> */
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/neutrino.h>
#include <sys/siginfo.h>

#define CODE (_PULSE_CODE_MINAVAIL + 1)

int main(int argc, char **argv)
{
    if (argc != 3) {
        fprintf(stderr, "usage: %s <fifo> <period_ms>\n", argv[0]);
        return 2;
    }
    char *e;
    long ms = strtol(argv[2], &e, 10);
    if (*e || ms <= 0) {
        fprintf(stderr, "bad period\n");
        return 2;
    }
    int fd = open(argv[1], O_WRONLY);
    if (fd < 0) {
        perror("open");
        return 2;
    }
    int chid = ChannelCreate(0);
    int coid = chid < 0 ? -1 : ConnectAttach(0, 0, chid, _NTO_SIDE_CHANNEL, 0);
    if (coid < 0) {
        perror("channel");
        return 2;
    }
    struct sigevent ev;
    SIGEV_PULSE_INIT(&ev, coid, 20, CODE, 0);
    timer_t tm;
    if (timer_create(CLOCK_MONOTONIC, &ev, &tm) != 0) {
        perror("timer_create");
        return 2;
    }
    struct itimerspec its;
    its.it_value.tv_sec = ms / 1000;
    its.it_value.tv_nsec = (ms % 1000) * 1000000L;
    its.it_interval = its.it_value;
    if (timer_settime(tm, 0, &its, NULL) != 0) {
        perror("timer_settime");
        return 2;
    }
    printf("event=SRC_READY\n");
    fflush(stdout);
    uint32_t seq = 0;
    for (;;) {
        struct _pulse p;
        if (MsgReceive(chid, &p, sizeof p, NULL) < 0) {
            if (errno == EINTR)
                continue;
            perror("MsgReceive");
            return 2;
        }
        if (p.code != CODE)
            continue;
        int32_t val = (int32_t)((seq / 10) % 2 ? 50 : 100);
        uint8_t b[8];
        memcpy(b, &seq, 4);
        memcpy(b + 4, &val, 4);
        if (write(fd, b, 8) != 8) {
            perror("write");
            return 2;
        }
        seq++;
    }
}
