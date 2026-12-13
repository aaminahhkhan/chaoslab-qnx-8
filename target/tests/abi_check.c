/* Compile-time check of the type widths the time arithmetic relies on, for both QNX targets. Built by scripts/build.sh. */
#include <stdint.h>
#include <stdio.h>
#include <time.h>

_Static_assert(sizeof(uint64_t) == 8, "nanosecond counters are 64-bit");
_Static_assert(sizeof(time_t) == 8, "time_t must be 64-bit so seconds * 1e9 cannot wrap in 32 bits");
_Static_assert(sizeof(struct timespec) == 16, "timespec layout: 64-bit seconds and nanoseconds");
_Static_assert(sizeof(long long) >= 8, "cycle counts need 64 bits");

int main(void)
{
    puts("abi_check ok");
    return 0;
}
