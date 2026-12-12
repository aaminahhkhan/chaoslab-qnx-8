/* /dev/chaoslab control grammar. Exact tokens, single spaces, one optional trailing newline,
 * printable ASCII only, bounded numbers. Anything else is -EINVAL and *out stays CMD_INVALID. */
#ifndef CHAOSLAB_CMD_H
#define CHAOSLAB_CMD_H
#include <errno.h>
#include <stddef.h>
#include <string.h>

enum chaos_cmd_kind { CMD_INVALID = 0, CMD_DUMP, CMD_LOAD_STOP, CMD_INJECT_KILL, CMD_INJECT_CPU_SPIKE };
/* Hogs run at or below the highest hog priority used in the campaigns (49): never at or above the
 * injector (45 is allowed below them) or the supervisor (60). */
enum { CMD_MAX_BYTES = 64, CPU_SPIKE_MIN_PRIO = 1, CPU_SPIKE_MAX_PRIO = 49, CPU_SPIKE_MAX_COUNT = 4 };

typedef struct { enum chaos_cmd_kind kind; int priority; int count; } chaos_cmd_t;

/* Parses a decimal field without sign, leading zeros or more than three digits; advances *cursor. */
static inline int chaos_cmd_number(const char **cursor, int *value)
{
    const char *p = *cursor;
    if (*p < '1' || *p > '9')
        return -EINVAL;
    int result = 0, digits = 0;
    while (*p >= '0' && *p <= '9') {
        if (++digits > 3)
            return -EINVAL;
        result = result * 10 + (*p++ - '0');
    }
    *cursor = p;
    *value = result;
    return 0;
}

static inline int chaos_cmd_parse(const char *text, size_t length, chaos_cmd_t *out)
{
    out->kind = CMD_INVALID;
    out->priority = out->count = 0;
    if (!text || length == 0 || length > CMD_MAX_BYTES || memchr(text, '\0', length))
        return -EINVAL;
    char line[CMD_MAX_BYTES + 1];
    memcpy(line, text, length);
    if (line[length - 1] == '\n')
        --length;
    line[length] = '\0';
    if (length == 0)
        return -EINVAL;
    for (size_t i = 0; i < length; ++i)
        if (line[i] < 0x20 || line[i] > 0x7e)
            return -EINVAL;
    if (strcmp(line, "dump") == 0) {
        out->kind = CMD_DUMP;
    } else if (strcmp(line, "load stop") == 0) {
        out->kind = CMD_LOAD_STOP;
    } else if (strcmp(line, "inject kill") == 0) {
        out->kind = CMD_INJECT_KILL;
    } else if (strncmp(line, "inject cpu_spike ", 17) == 0) {
        const char *p = line + 17;
        int priority, count;
        if (chaos_cmd_number(&p, &priority) != 0 || *p++ != ' ' ||
            chaos_cmd_number(&p, &count) != 0 || *p != '\0' ||
            priority < CPU_SPIKE_MIN_PRIO || priority > CPU_SPIKE_MAX_PRIO ||
            count < 1 || count > CPU_SPIKE_MAX_COUNT)
            return -EINVAL;
        out->kind = CMD_INJECT_CPU_SPIKE;
        out->priority = priority;
        out->count = count;
    } else {
        return -EINVAL;
    }
    return 0;
}
#endif
