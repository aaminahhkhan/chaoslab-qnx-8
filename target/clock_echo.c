/* Pair a guest monotonic timestamp with a host request/response interval. */
#include <stdio.h>
#include "chaos_proto.h"

int main(void)
{
    char request[32];
    while (fgets(request, sizeof request, stdin)) {
        printf("%llu\n", (unsigned long long)now_ns());
        if (fflush(stdout) != 0)
            return 1;
    }
    return ferror(stdin) ? 1 : 0;
}
