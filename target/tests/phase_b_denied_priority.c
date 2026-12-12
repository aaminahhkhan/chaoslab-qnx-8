/* Inject a denied FIFO request and catch any attempted IPC after it. */
#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/dispatch.h>

int __wrap_pthread_setschedparam(pthread_t thread, int policy, const struct sched_param *param)
{
    (void)thread;
    (void)policy;
    (void)param;
    fputs("fixture: SCHED_FIFO denied with EPERM\n", stderr);
    return EPERM;
}

static void unexpected_ipc(void)
{
    fputs("fixture: IPC reached despite scheduling denial\n", stderr);
    _Exit(42);
}

int __wrap_name_open(const char *name, int flags)
{
    (void)name;
    (void)flags;
    unexpected_ipc();
    return -1;
}

name_attach_t *__wrap_name_attach(dispatch_t *dispatch, const char *path, unsigned flags)
{
    (void)dispatch;
    (void)path;
    (void)flags;
    unexpected_ipc();
    return NULL;
}
