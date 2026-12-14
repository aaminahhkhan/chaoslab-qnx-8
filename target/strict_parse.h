/* strict_parse.h - plain unsigned decimal parsing for command-line numbers.
 * Accepts only digits (no sign, space, prefix or trailing text) that fit in 32 bits. Returns 0 and stores the value,
 * or returns -1 and leaves *out unchanged. The old C-library call would turn "-1" into a huge unsigned wait and "12abc" into 12. */
#ifndef CHAOSLAB_STRICT_PARSE_H
#define CHAOSLAB_STRICT_PARSE_H
#include <stdint.h>
#include <stddef.h>

static inline int strict_parse_u32(const char *text, unsigned *out)
{
    if (!text || !*text || !out)
        return -1;
    uint64_t value = 0;
    for (const char *p = text; *p; ++p) {
        if (*p < '0' || *p > '9')
            return -1;
        value = value * 10 + (uint64_t)(*p - '0');
        if (value > 0xFFFFFFFFu)
            return -1;
    }
    *out = (unsigned)value;
    return 0;
}
#endif
