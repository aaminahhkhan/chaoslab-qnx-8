/* Test client for /dev/chaoslab: drop to a uid, then write or read one file.
 *   chaoslab_client write UID PATH TEXT      TEXT may use \n and \0 escapes (decoded here)
 *   chaoslab_client read  UID PATH           reads to EOF, reports bytes and read() calls */
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

int main(int argc, char **argv)
{
    if (argc < 4)
        return 2;
    const long uid = strtol(argv[2], NULL, 10);
    if (uid != -1 && setuid((uid_t)uid) != 0) {
        printf("CLIENT_ERROR setuid errno=%d\n", errno);
        return 1;
    }
    alarm(10);
    if (strcmp(argv[1], "write") == 0 && argc == 5) {
        char buffer[512];
        size_t length = 0;
        for (const char *p = argv[4]; *p && length < sizeof buffer; ++p) {
            if (p[0] == '\\' && p[1] == 'n') { buffer[length++] = '\n'; ++p; }
            else if (p[0] == '\\' && p[1] == '0') { buffer[length++] = '\0'; ++p; }
            else buffer[length++] = *p;
        }
        const int fd = open(argv[3], O_WRONLY);
        if (fd == -1) { printf("CLIENT_RESULT op=open uid=%ld errno=%d\n", uid, errno); return 1; }
        const ssize_t written = write(fd, buffer, length);
        printf("CLIENT_RESULT op=write uid=%ld bytes=%zd errno=%d\n", uid, written, written < 0 ? errno : 0);
        close(fd);
        return written == (ssize_t)length ? 0 : 1;
    }
    if (strcmp(argv[1], "read") == 0 && argc == 4) {
        const int fd = open(argv[3], O_RDONLY);
        if (fd == -1) { printf("CLIENT_RESULT op=open uid=%ld errno=%d\n", uid, errno); return 1; }
        char buffer[256];
        long total = 0, calls = 0;
        ssize_t n;
        while ((n = read(fd, buffer, sizeof buffer)) > 0) { total += n; ++calls; }
        printf("CLIENT_RESULT op=read uid=%ld bytes=%ld calls=%ld errno=%d\n", uid, total, calls, n < 0 ? errno : 0);
        close(fd);
        return n < 0;
    }
    return 2;
}
