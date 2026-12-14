/* /dev/chaoslab resource manager (Tier 4, priority 10).
 *   status   (read)  state, cause, ring and run counters, handler priority
 *   metrics  (read)  attempt counters and one line per accepted run (id, command, state, rc)
 *   recorder (read)  the last drained trigger dump
 *   control  (write) dump | load stop | inject kill | inject cpu_spike <prio> <n>
 *
 * Writes are checked in this order: sender (euid 0) -> grammar -> rate limit -> bounded queue. Only an
 * accepted command gets a run id; a Tier-4 executor thread then runs it and records a separate outcome.
 * `inject kill` goes through chaos_inject (lease and capability), never straight to Tier 1 or 2.
 * The channel is FIXED_PRIORITY so the handler thread never inherits a client's priority. */
#include <errno.h>
#include <sys/iofunc.h>
#include <fcntl.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/dispatch.h>
#include <sys/iofunc.h>
#include <sys/mman.h>
#include <sys/resmgr.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#include "chaoslab_cmd.h"
#include "flight_dump_writer.h"
#include "supervision_control.h"

enum { RM_PRIORITY = 10, HISTORY = 16, QUEUE_DEPTH = 8, RATE_BURST = 5, RATE_PER_SEC = 5,
       TEXT_MAX = 4096, CHUNK_MAX = 8192, MAX_HOGS = 8, HOG_SECONDS = 30 };
enum file_kind { FILE_STATUS, FILE_METRICS, FILE_RECORDER, FILE_CONTROL, FILE_COUNT };
enum run_state { RUN_QUEUED, RUN_RUNNING, RUN_DONE, RUN_FAILED };
static const char *const STATE_NAMES[] = { "QUEUED", "RUNNING", "DONE", "FAILED" };
static const char *const CMD_NAMES[] = { "invalid", "dump", "load_stop", "inject_kill", "inject_cpu_spike" };

typedef struct { uint32_t id; chaos_cmd_t cmd; enum run_state state; int rc; } run_t;
typedef struct { iofunc_attr_t attr; enum file_kind kind; } chaos_attr_t;

static struct {
    const char *actuator_name, *ring_name, *dump_dir, *trigger_dump, *inject_path, *hog_path, *token;
    int sup_pid, sup_chid, robot_pid;
    meta_t meta[MAX_META];
    int meta_count;
} config;

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static pthread_cond_t wake = PTHREAD_COND_INITIALIZER;
static run_t history[HISTORY];
static uint32_t queue[QUEUE_DEPTH];
static unsigned queue_head, queue_len;
static uint32_t next_id = 1;
static unsigned long accepted, rej_malformed, rej_unauth, rej_rate, rej_full, reads;
static double tokens = RATE_BURST;
static uint64_t last_refill_ns;
static pid_t hogs[MAX_HOGS];
static int hog_count;
static const simulated_actuator_t *actuator;
static const fr_ring_t *ring;
static fr_slot_t *snapshot_events;
static chaos_attr_t attrs[FILE_COUNT];
static char text[TEXT_MAX];
static char chunk[CHUNK_MAX];

static run_t *run_slot(uint32_t id) { return &history[(id - 1) % HISTORY]; }

static int build_status(void)
{
    const unsigned mode = atomic_load(&actuator->mode);
    const actuator_stop_t stop = actuator_latest_stop(actuator);
    return snprintf(text, sizeof text,
        "state=%s\ncause=%u\nstop_count=%u\nring_head=%llu\nring_frozen=%u\nring_lost_after_freeze=%llu\n"
        "last_run_id=%u\nhandler_priority=%d\n",
        mode == ACTUATOR_STOPPED ? "STOPPED" : mode == ACTUATOR_RUNNING ? "RUNNING" : "SAFE_ESTOP",
        stop.cause, atomic_load(&actuator->stop_count),
        (unsigned long long)atomic_load(&ring->head), atomic_load(&ring->frozen),
        (unsigned long long)atomic_load(&ring->lost_after_freeze), next_id - 1, fr_current_priority());
}

static int build_metrics(void)
{
    int n = snprintf(text, sizeof text,
        "accepted=%lu\nrejected_malformed=%lu\nrejected_unauthorized=%lu\nrejected_rate_limited=%lu\n"
        "rejected_queue_full=%lu\nreads=%lu\nhandler_priority=%d\nhistory_dropped=%u\n",
        accepted, rej_malformed, rej_unauth, rej_rate, rej_full, reads, fr_current_priority(),
        next_id - 1 > HISTORY ? next_id - 1 - HISTORY : 0);
    const uint32_t first = next_id - 1 > HISTORY ? next_id - HISTORY : 1;
    for (uint32_t id = first; id < next_id && n < TEXT_MAX - 96; ++id) {
        const run_t *run = run_slot(id);
        n += snprintf(text + n, sizeof text - (size_t)n, "run id=%u cmd=%s state=%s rc=%d\n", run->id,
                      CMD_NAMES[run->cmd.kind], STATE_NAMES[run->state], run->rc);
    }
    return n;
}

static int io_read(resmgr_context_t *ctp, io_read_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_read_verify(ctp, msg, ocb, NULL);
    if (status != EOK)
        return status;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE)
        return ENOSYS;
    const enum file_kind kind = ((chaos_attr_t *)ocb->attr)->kind;
    size_t available = 0;
    int read_error = EOK;   /* C-6: a recorder read that cannot be served is an error, not an empty file */
    const char *source = text;
    pthread_mutex_lock(&lock);
    ++reads;
    if (kind == FILE_STATUS) {
        available = (size_t)build_status();
    } else if (kind == FILE_METRICS) {
        available = (size_t)build_metrics();
    } else if (kind == FILE_RECORDER) {
        const int fd = open(config.trigger_dump, O_RDONLY);
        if (fd != -1) {
            size_t want = msg->i.nbytes < CHUNK_MAX ? msg->i.nbytes : CHUNK_MAX;
            const ssize_t got = pread(fd, chunk, want, ocb->offset);
            const int pread_errno = errno;
            close(fd);
            if (got < 0)
                read_error = pread_errno ? pread_errno : EIO;
            available = got > 0 ? (size_t)got : 0;
            source = chunk;
        } else {
            read_error = errno ? errno : EIO;
        }
    }
    pthread_mutex_unlock(&lock);
    if (read_error != EOK)
        return read_error;
    if (kind == FILE_CONTROL)
        return EBADF;
    size_t offset = kind == FILE_RECORDER ? 0 : (size_t)ocb->offset;
    size_t count = 0;
    if (offset < available) {
        count = available - offset;
        if (count > msg->i.nbytes)
            count = msg->i.nbytes;
    }
    _IO_SET_READ_NBYTES(ctp, count);
    if (count == 0)
        return _RESMGR_NPARTS(0);
    SETIOV(ctp->iov, (void *)(uintptr_t)(source + offset), count);
    ocb->offset += count;
    return _RESMGR_NPARTS(1);
}

static int enqueue(const chaos_cmd_t *cmd)
{
    const uint64_t now = now_ns();
    tokens += (double)(now - last_refill_ns) / 1e9 * RATE_PER_SEC;
    if (tokens > RATE_BURST)
        tokens = RATE_BURST;
    last_refill_ns = now;
    if (tokens < 1.0) {
        ++rej_rate;
        return EAGAIN;
    }
    if (queue_len >= QUEUE_DEPTH) {
        ++rej_full;
        return EBUSY;
    }
    tokens -= 1.0;
    const uint32_t id = next_id++;
    *run_slot(id) = (run_t){ .id = id, .cmd = *cmd, .state = RUN_QUEUED, .rc = 0 };
    queue[(queue_head + queue_len++) % QUEUE_DEPTH] = id;
    ++accepted;
    pthread_cond_signal(&wake);
    return EOK;
}

static int io_write(resmgr_context_t *ctp, io_write_t *msg, RESMGR_OCB_T *ocb)
{
    int status = iofunc_write_verify(ctp, msg, ocb, NULL);
    if (status != EOK)
        return status;
    if ((msg->i.xtype & _IO_XTYPE_MASK) != _IO_XTYPE_NONE)
        return ENOSYS;
    if (((chaos_attr_t *)ocb->attr)->kind != FILE_CONTROL)
        return EBADF;
    const size_t bytes = msg->i.nbytes;
    struct _client_info client;
    int result = EOK;
    pthread_mutex_lock(&lock);
    if (ConnectClientInfo(ctp->info.scoid, &client, 0) == -1 || client.cred.euid != 0) {
        ++rej_unauth;
        result = EPERM;
    } else if (bytes == 0 || bytes > CMD_MAX_BYTES) {
        ++rej_malformed;
        result = EINVAL;
    } else {
        char line[CMD_MAX_BYTES];
        chaos_cmd_t cmd;
        if (resmgr_msgread(ctp, line, bytes, sizeof msg->i) != (int)bytes ||
            chaos_cmd_parse(line, bytes, &cmd) != 0) {
            ++rej_malformed;
            result = EINVAL;
        } else {
            result = enqueue(&cmd);
        }
    }
    pthread_mutex_unlock(&lock);
    if (result != EOK)
        return result;
    _IO_SET_WRITE_NBYTES(ctp, bytes);
    return _RESMGR_NPARTS(0);
}

static int spawn_wait(const char *path, char *const argv[], int *rc)
{
    pid_t pid;
    if (posix_spawn(&pid, path, NULL, NULL, argv, environ) != 0)
        return -1;
    int wstatus = 0;
    if (waitpid(pid, &wstatus, 0) == -1)
        return -1;
    *rc = WIFEXITED(wstatus) ? WEXITSTATUS(wstatus) : 128 + WTERMSIG(wstatus);
    return 0;
}

static int run_dump(uint32_t id)
{
    fr_snapshot_t s;
    fr_snapshot(ring, snapshot_events, &s);
    char path[512];
    if (snprintf(path, sizeof path, "%s/manual-%u.txt", config.dump_dir, id) >= (int)sizeof path)
        return ENAMETOOLONG;
    return write_dump(path, (const fr_ring_t *)ring, snapshot_events, &s, config.meta, config.meta_count) == 0
           ? 0 : errno ? errno : EIO;
}

static int stop_hogs(void)
{
    for (int i = 0; i < hog_count; ++i) {
        kill(hogs[i], SIGTERM);
        waitpid(hogs[i], NULL, 0);
    }
    hog_count = 0;
    return 0;
}

static int run_spike(const chaos_cmd_t *cmd)
{
    if (hog_count + cmd->count > MAX_HOGS)
        return EBUSY;
    char priority[8], seconds[8];
    snprintf(priority, sizeof priority, "%d", cmd->priority);
    snprintf(seconds, sizeof seconds, "%d", HOG_SECONDS);
    char *const argv[] = { (char *)config.hog_path, priority, seconds, NULL };
    for (int i = 0; i < cmd->count; ++i) {
        const int spawn_rc = posix_spawn(&hogs[hog_count], config.hog_path, NULL, NULL, argv, environ);
        if (spawn_rc != 0)
            return spawn_rc;    /* posix_spawn returns the error number; errno is not set reliably */
        ++hog_count;
    }
    return 0;
}

static int run_kill(void)
{
    char sup_pid[16], sup_chid[16], robot[16];
    snprintf(sup_pid, sizeof sup_pid, "%d", config.sup_pid);
    snprintf(sup_chid, sizeof sup_chid, "%d", config.sup_chid);
    snprintf(robot, sizeof robot, "%d", config.robot_pid);
    char *const argv[] = { (char *)config.inject_path, "kill", sup_pid, sup_chid, (char *)config.token,
                           robot, NULL };
    int rc = 0;
    return spawn_wait(config.inject_path, argv, &rc) == 0 ? rc : EIO;
}

static void *executor(void *unused)
{
    (void)unused;
    for (;;) {
        pthread_mutex_lock(&lock);
        while (queue_len == 0)
            pthread_cond_wait(&wake, &lock);
        const uint32_t id = queue[queue_head];
        queue_head = (queue_head + 1) % QUEUE_DEPTH;
        --queue_len;
        run_t *run = run_slot(id);
        run->state = RUN_RUNNING;
        const chaos_cmd_t cmd = run->cmd;
        pthread_mutex_unlock(&lock);
        int rc = 0;
        switch (cmd.kind) {
        case CMD_DUMP: rc = run_dump(id); break;
        case CMD_LOAD_STOP: rc = stop_hogs(); break;
        case CMD_INJECT_CPU_SPIKE: rc = run_spike(&cmd); break;
        case CMD_INJECT_KILL: rc = run_kill(); break;
        default: rc = EINVAL;
        }
        pthread_mutex_lock(&lock);
        run->rc = rc;
        run->state = rc == 0 ? RUN_DONE : RUN_FAILED;
        pthread_mutex_unlock(&lock);
    }
    return NULL;
}

static const void *map_shared(const char *name, size_t minimum)
{
    const int fd = shm_open(name, O_RDONLY, 0);
    if (fd == -1)
        return NULL;
    struct stat info;
    if (fstat(fd, &info) == -1 || (size_t)info.st_size < minimum) {
        close(fd);
        return NULL;
    }
    void *mapped = mmap(NULL, (size_t)info.st_size, PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    return mapped == MAP_FAILED ? NULL : mapped;
}

static int parse_args(int argc, char **argv)
{
    for (int i = 1; i + 1 < argc; i += 2) {
        const char *key = argv[i], *value = argv[i + 1];
        if (!strcmp(key, "--actuator")) config.actuator_name = value;
        else if (!strcmp(key, "--ring")) config.ring_name = value;
        else if (!strcmp(key, "--token")) config.token = value;
        else if (!strcmp(key, "--sup-pid")) config.sup_pid = supervision_parse_id(value);
        else if (!strcmp(key, "--sup-chid")) config.sup_chid = supervision_parse_id(value);
        else if (!strcmp(key, "--robot-pid")) config.robot_pid = supervision_parse_id(value);
        else if (!strcmp(key, "--dump-dir")) config.dump_dir = value;
        else if (!strcmp(key, "--trigger-dump")) config.trigger_dump = value;
        else if (!strcmp(key, "--inject")) config.inject_path = value;
        else if (!strcmp(key, "--hog")) config.hog_path = value;
        else if (!strcmp(key, "--meta") && config.meta_count < MAX_META) {
            const char *equals = strchr(value, '=');
            meta_t *m = &config.meta[config.meta_count];
            if (!equals || equals == value || (size_t)(equals - value) >= sizeof m->key ||
                strlen(equals + 1) >= sizeof m->value || !valid_token(equals + 1))
                return -1;
            snprintf(m->key, sizeof m->key, "%.*s", (int)(equals - value), value);
            snprintf(m->value, sizeof m->value, "%s", equals + 1);
            ++config.meta_count;
        } else return -1;
    }
    if (!config.actuator_name || !config.ring_name || !config.token || !config.dump_dir ||
        !config.trigger_dump || !config.inject_path || !config.hog_path || config.sup_pid < 1 ||
        config.sup_chid < 0 || config.robot_pid < 2 || !supervision_capability(config.token))
        return -1;
    for (size_t i = 0; i < sizeof REQUIRED / sizeof *REQUIRED; ++i)
        if (!meta_value(config.meta, config.meta_count, REQUIRED[i]))
            return -1;
    return 0;
}

int main(int argc, char **argv)
{
    if (argc % 2 != 1 || parse_args(argc, argv) != 0) {
        fprintf(stderr, "chaoslab_rm: bad arguments\n");
        return 2;
    }
    if (configure_fifo("chaoslab_rm", RM_PRIORITY) != 0)
        return 1;
    actuator = map_shared(config.actuator_name, sizeof *actuator);
    ring = map_shared(config.ring_name, sizeof(fr_ring_t));
    if (!actuator || actuator->abi != ACTUATOR_ABI || !ring || ring->magic != FR_MAGIC ||
        ring->capacity == 0 || ring->capacity > (1u << 20))
        return 1;
    snapshot_events = calloc(ring->capacity, sizeof *snapshot_events);
    if (!snapshot_events)
        return 1;
    last_refill_ns = now_ns();
    pthread_attr_t attr;
    struct sched_param param = { .sched_priority = RM_PRIORITY };
    pthread_t thread;
    if (pthread_attr_init(&attr) != 0 ||
        pthread_attr_setinheritsched(&attr, PTHREAD_EXPLICIT_SCHED) != 0 ||
        pthread_attr_setschedpolicy(&attr, SCHED_FIFO) != 0 ||
        pthread_attr_setschedparam(&attr, &param) != 0)
        return 1;
    if (pthread_create(&thread, &attr, executor, NULL) != 0)
        return 1;

    const int chid = ChannelCreate(_NTO_CHF_FIXED_PRIORITY | _NTO_CHF_UNBLOCK | _NTO_CHF_COID_DISCONNECT);
    dispatch_t *dpp = chid == -1 ? NULL : dispatch_create_channel(chid, DISPATCH_FLAG_NOLOCK);
    if (!dpp)
        return 1;
    resmgr_attr_t resmgr_attr = { .nparts_max = 1, .msg_max_size = 4096 };
    resmgr_connect_funcs_t connect_funcs;
    resmgr_io_funcs_t io_funcs;
    iofunc_func_init(_RESMGR_CONNECT_NFUNCS, &connect_funcs, _RESMGR_IO_NFUNCS, &io_funcs);
    io_funcs.read = io_read;
    io_funcs.write = io_write;
    static const char *const paths[FILE_COUNT] = { "/dev/chaoslab/status", "/dev/chaoslab/metrics",
                                                    "/dev/chaoslab/recorder", "/dev/chaoslab/control" };
    for (int i = 0; i < FILE_COUNT; ++i) {
        iofunc_attr_init(&attrs[i].attr, S_IFREG | (i == FILE_CONTROL ? 0666 : 0444), NULL, NULL);
        attrs[i].kind = (enum file_kind)i;
        if (resmgr_attach(dpp, &resmgr_attr, paths[i], _FTYPE_ANY, 0, &connect_funcs, &io_funcs,
                          &attrs[i].attr) == -1) {
            perror("resmgr_attach");
            return 1;
        }
    }
    dispatch_context_t *ctp = dispatch_context_alloc(dpp);
    if (!ctp)
        return 1;
    printf("CHAOSLAB_RM_READY priority=%d\n", fr_current_priority());
    fflush(stdout);
    for (;;) {
        if ((ctp = dispatch_block(ctp)) == NULL) {
            if (errno == EINTR)
                continue;
            return 1;
        }
        dispatch_handler(ctp);
    }
}
