/* sensor_rm.c - resource-manager dependency: /dev/h2_sensor returns an 8-digit reading on every read().
 * Fault: SIGSTOP freezes it, so a client's read() never returns; SIGKILL ends it, so read() fails. */
#include <errno.h>
#include <stdint.h>
#include <string.h>
#include <sys/iofunc.h>
#include <sys/dispatch.h>
#include "h2_common.h"

static char text[16];
static uint64_t reading;

static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    const int status = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (status != EOK) return status;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE) return ENOSYS;
    const int n = snprintf(text, sizeof text, "%08llu", (unsigned long long)(++reading % 100000000ull));
    if (n != 8) return EIO;
    size_t count = (size_t)n < msg->i.nbytes ? (size_t)n : msg->i.nbytes;
    _IO_SET_READ_NBYTES(ctp, count);
    if (count == 0) return _RESMGR_NPARTS(0);
    SETIOV(ctp->iov, text, count);
    return _RESMGR_NPARTS(1);
}

int main(void)
{
    if (h2_priority("sensor_rm", H2_DEP_PRIORITY) != 0) return 1;
    dispatch_t *dpp = dispatch_create();
    if (!dpp) { perror("sensor_rm: dispatch_create"); return 1; }
    resmgr_attr_t rattr = { .nparts_max = 1, .msg_max_size = 2048 };
    resmgr_connect_funcs_t cf;
    resmgr_io_funcs_t iof;
    iofunc_attr_t attr;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &cf, _RESMGR_IO_NFUNCS, &iof);
    iof.read = io_read;
    iofunc_attr_init(&attr, S_IFREG | 0444, NULL, NULL);
    if (resmgr_attach(dpp, &rattr, H2_RM_PATH, _FTYPE_ANY, 0, &cf, &iof, &attr) == -1) {
        perror("sensor_rm: resmgr_attach");
        return 1;
    }
    dispatch_context_t *ctp = dispatch_context_alloc(dpp);
    if (!ctp) { perror("sensor_rm: context"); return 1; }
    printf("RM_READY\n");
    fflush(stdout);
    for (;;) {
        dispatch_context_t *next = dispatch_block(ctp);
        if (!next) { perror("sensor_rm: dispatch_block"); continue; }
        ctp = next;
        if (dispatch_handler(ctp) == -1) perror("sensor_rm: dispatch_handler");
    }
}
