/* Guest unit tests for the /dev/chaoslab control grammar. */
#include <stdio.h>
#include <string.h>
#include "chaoslab_cmd.h"

static int checks, failed;
#define CHECK(cond) do { ++checks; if (!(cond)) { ++failed; \
    printf("FAIL line %d: %s\n", __LINE__, #cond); } } while (0)

static int parse(const char *text, chaos_cmd_t *cmd)
{
    return chaos_cmd_parse(text, strlen(text), cmd);
}

static void accepts(const char *text, enum chaos_cmd_kind kind, int priority, int count)
{
    chaos_cmd_t cmd = { CMD_INVALID, -1, -1 };
    const int rc = parse(text, &cmd);
    ++checks;
    if (rc != 0 || cmd.kind != kind || cmd.priority != priority || cmd.count != count) {
        ++failed;
        printf("FAIL accept [%s] rc=%d kind=%d prio=%d count=%d\n", text, rc, cmd.kind, cmd.priority, cmd.count);
    }
}

static void rejects(const char *text)
{
    chaos_cmd_t cmd = { CMD_INVALID, -1, -1 };
    const int rc = parse(text, &cmd);
    ++checks;
    if (rc != -EINVAL || cmd.kind != CMD_INVALID) {
        ++failed;
        printf("FAIL reject [%s] rc=%d kind=%d\n", text, rc, cmd.kind);
    }
}

int main(void)
{
    accepts("dump", CMD_DUMP, 0, 0);
    accepts("dump\n", CMD_DUMP, 0, 0);                  /* echo appends a newline */
    accepts("load stop", CMD_LOAD_STOP, 0, 0);
    accepts("inject kill\n", CMD_INJECT_KILL, 0, 0);
    accepts("inject cpu_spike 49 4", CMD_INJECT_CPU_SPIKE, 49, 4);
    accepts("inject cpu_spike 1 1\n", CMD_INJECT_CPU_SPIKE, 1, 1);

    rejects("");
    rejects("\n");
    rejects("dump\n\n");                                /* only one trailing newline */
    rejects("dump\r\n");
    rejects(" dump");
    rejects("dump ");
    rejects("DUMP");
    rejects("dumpx");
    rejects("dump now");
    rejects("load  stop");                              /* exactly one space */
    rejects("load");
    rejects("inject");
    rejects("inject kill now");
    rejects("inject kill 1");
    rejects("inject cpu_spike");
    rejects("inject cpu_spike 10");
    rejects("inject cpu_spike 10 2 3");
    rejects("inject cpu_spike 0 1");                    /* priority below range */
    rejects("inject cpu_spike 50 1");                   /* priority above the hog range */
    rejects("inject cpu_spike 60 1");                   /* never at or above the supervisor */
    rejects("inject cpu_spike 99999999999 1");
    rejects("inject cpu_spike 4294967297 1");           /* ten digits: wraps to 1 in 32 bits, so the digit cap must refuse it */
    rejects("inject cpu_spike 10 4294967297");
    rejects("inject cpu_spike -5 1");
    rejects("inject cpu_spike +5 1");
    rejects("inject cpu_spike 05 1");                   /* no leading zeros */
    rejects("inject cpu_spike 10 0");
    rejects("inject cpu_spike 10 5");                   /* count above the cap */
    rejects("inject cpu_spike 1e1 1");
    rejects("inject cpu_spike 0x10 1");
    rejects("rm -rf /");

    chaos_cmd_t cmd = { CMD_INVALID, -1, -1 };
    CHECK(chaos_cmd_parse("dump\0junk", 9, &cmd) == -EINVAL);          /* embedded NUL */
    CHECK(chaos_cmd_parse("dump", 0, &cmd) == -EINVAL);
    CHECK(chaos_cmd_parse(NULL, 0, &cmd) == -EINVAL);
    char big[CMD_MAX_BYTES + 8];
    memset(big, 'a', sizeof big);
    CHECK(chaos_cmd_parse(big, CMD_MAX_BYTES + 1, &cmd) == -EINVAL);   /* oversize */
    CHECK(chaos_cmd_parse(big, sizeof big, &cmd) == -EINVAL);
    CHECK(cmd.kind == CMD_INVALID);                                    /* nothing leaks on error */

    printf("CMD_UNIT checks=%d failed=%d\n", checks, failed);
    return failed ? 1 : 0;
}
