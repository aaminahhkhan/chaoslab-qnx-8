/* Guest unit tests for trial_deadline.h: argument parsing, overflow guards and the actual wait (run on the QNX guest). */
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include "trial_deadline.h"

static int checks, failed;
#define CHECK(cond) do { ++checks; if (!(cond)) { ++failed; \
    printf("FAIL line %d: %s\n", __LINE__, #cond); } } while (0)

static void bad_text(const char *text, uint64_t offset)
{
    const int rc = wait_for_trial_deadline(text, offset);
    ++checks;
    if (rc != EINVAL) {
        ++failed;
        printf("FAIL bad text [%s] offset=%llu rc=%d (want EINVAL)\n", text, (unsigned long long)offset, rc);
    }
}

int main(void)
{
    if (configure_fifo("trial_deadline_unit", 10) != 0)
        return 2;
    /* Text that is not a plain decimal number is refused before any wait. */
    bad_text("", 0);
    bad_text("abc", 0);
    bad_text("-1", 0);
    bad_text("+5", 0);
    bad_text(" 5", 0);
    bad_text("12x", 0);
    bad_text("18446744073709551616", 0);                 /* one above UINT64_MAX */
    bad_text("99999999999999999999999", 0);
    /* Offset arithmetic must not wrap. */
    bad_text("18446744073709551615", 1);
    bad_text("18446744073709551515", 101);               /* UINT64_MAX - 100 + 101 wraps */
    /* A deadline too close to UINT64_MAX would wrap once the receive budget is added. */
    CHECK(wait_until_trial_time(UINT64_MAX) == EINVAL);
    CHECK(wait_until_trial_time(UINT64_MAX - COMMAND_IPC_BUDGET_NS + 1) == EINVAL);
    CHECK(wait_for_trial_deadline("18446744073709551515", 100) == EINVAL);   /* sum is UINT64_MAX - 0: over the budget guard */

    /* A deadline already in the past returns at once and succeeds. */
    uint64_t start = now_ns();
    CHECK(wait_until_trial_time(start) == 0);
    CHECK(now_ns() - start < 500000000ull);

    /* A deadline 30 ms ahead really waits for it. */
    start = now_ns();
    CHECK(wait_until_trial_time(start + 30000000ull) == 0);
    uint64_t elapsed = now_ns() - start;
    CHECK(elapsed >= 29000000ull);
    CHECK(elapsed < 500000000ull);

    /* The offset is added to the parsed deadline. */
    char text[32];
    start = now_ns();
    snprintf(text, sizeof text, "%llu", (unsigned long long)(start + 20000000ull));
    CHECK(wait_for_trial_deadline(text, 25000000ull) == 0);
    elapsed = now_ns() - start;
    CHECK(elapsed >= 44000000ull);
    CHECK(elapsed < 500000000ull);

    printf("TRIAL_DEADLINE_UNIT checks=%d failed=%d\n", checks, failed);
    return failed ? 1 : 0;
}
