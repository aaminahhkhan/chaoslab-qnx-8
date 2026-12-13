/* Malformed-input client for /dev/chaoslab. Run as root on the guest while the resource manager is up:
 *   chaoslab_rm_fuzz /dev/chaoslab
 * Every malformed write must be refused and must not change the "accepted" counter; the manager must keep answering reads
 * and must still accept a valid command at the end. Output: one FUZZ line per case, then FUZZ_SUMMARY. Exit 0 only if
 * every case behaved as required. */
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int failures, cases;
static char dir[128];

static long counter(const char *name)
{
    char path[160], text[2048];
    snprintf(path, sizeof path, "%s/metrics", dir);
    const int fd = open(path, O_RDONLY);
    if (fd == -1)
        return -1;
    const ssize_t n = read(fd, text, sizeof text - 1);
    close(fd);
    if (n <= 0)
        return -1;
    text[n] = '\0';
    const size_t len = strlen(name);
    for (char *line = text; line && *line; line = strchr(line, '\n') ? strchr(line, '\n') + 1 : NULL)
        if (strncmp(line, name, len) == 0 && line[len] == '=')
            return strtol(line + len + 1, NULL, 10);
    return -1;
}

static int control(void)
{
    char path[160];
    snprintf(path, sizeof path, "%s/control", dir);
    return open(path, O_WRONLY);
}

/* A malformed write: the write must fail (or write nothing), "accepted" must not move, the manager must still answer. */
static void malformed(const char *name, const void *data, size_t length)
{
    ++cases;
    const long before = counter("accepted");
    const int fd = control();
    ssize_t rc = -2;
    int err = 0;
    if (fd != -1) {
        errno = 0;
        rc = write(fd, data, length);
        err = errno;
        close(fd);
    }
    const long after = counter("accepted");
    const int refused = fd != -1 && (rc < 0 || (length == 0 && rc == 0));
    const int ok = refused && before >= 0 && after == before;
    printf("FUZZ case=%s len=%zu rc=%zd errno=%d accepted_before=%ld accepted_after=%ld %s\n", name, length, rc, err, before,
           after, ok ? "OK" : "BAD");
    if (!ok)
        ++failures;
}

static void expect_open_fail_or_io_fail(const char *name, const char *file, int flags, int do_write)
{
    ++cases;
    char path[160];
    snprintf(path, sizeof path, "%s/%s", dir, file);
    const int fd = open(path, flags);
    ssize_t rc = -2;
    int err = 0;
    if (fd != -1) {
        char byte[8] = "dump\n";
        errno = 0;
        rc = do_write ? write(fd, byte, 5) : read(fd, byte, sizeof byte);
        err = errno;
        close(fd);
    }
    const int ok = fd == -1 || rc < 0;
    printf("FUZZ case=%s opened=%d rc=%zd errno=%d %s\n", name, fd != -1, rc, err, ok ? "OK" : "BAD");
    if (!ok)
        ++failures;
}

int main(int argc, char **argv)
{
    if (argc != 2 || strlen(argv[1]) >= sizeof dir)
        return 2;
    snprintf(dir, sizeof dir, "%s", argv[1]);
    alarm(60);
    malformed("zero_length", "", 0);
    malformed("one_over_max", "dump                                                             ", 65);
    malformed("exactly_max_invalid", "dumpdumpdumpdumpdumpdumpdumpdumpdumpdumpdumpdumpdumpdumpdumpdump", 64);
    char big[65536];
    memset(big, 'a', sizeof big);
    malformed("mid_size_1000", big, 1000);               /* fits the receive buffer, so the manager must refuse it by length */
    malformed("mid_size_2000", big, 2000);
    malformed("oversize", big, sizeof big);
    malformed("embedded_nul", "dump\0x", 6);
    malformed("high_bit", "\xff\xfe\xfd\xfc", 4);
    malformed("control_chars", "dump\x01\x02", 6);
    malformed("double_newline", "dump\n\n", 6);
    malformed("crlf", "dump\r\n", 6);
    malformed("no_arguments", "inject cpu_spike", 16);
    malformed("priority_zero", "inject cpu_spike 0 1", 20);
    malformed("count_zero", "inject cpu_spike 5 0", 20);
    malformed("number_overflow", "inject cpu_spike 99999999999999999999 1", 38);
    malformed("negative", "inject cpu_spike -5 1", 21);
    malformed("leading_zero", "inject cpu_spike 05 1", 21);
    expect_open_fail_or_io_fail("read_control", "control", O_RDONLY, 0);
    expect_open_fail_or_io_fail("write_status", "status", O_WRONLY, 1);
    expect_open_fail_or_io_fail("write_metrics", "metrics", O_WRONLY, 1);

    ++cases;
    char path[160];
    snprintf(path, sizeof path, "%s/status", dir);
    const int fd = open(path, O_RDONLY);
    char text[512];
    ssize_t rc = -2;
    if (fd != -1 && lseek(fd, (off_t)INT64_MAX / 2, SEEK_SET) != (off_t)-1)
        rc = read(fd, text, sizeof text);
    printf("FUZZ case=huge_offset rc=%zd %s\n", rc, rc <= 0 ? "OK" : "BAD");
    if (rc > 0)
        ++failures;
    if (fd != -1)
        close(fd);

    ++cases;
    const long before = counter("accepted");
    const int cfd = control();
    const ssize_t wrote = cfd == -1 ? -1 : write(cfd, "dump\n", 5);
    if (cfd != -1)
        close(cfd);
    usleep(300000);
    const long after = counter("accepted");
    const int ok = wrote == 5 && after == before + 1;
    printf("FUZZ case=valid_after wrote=%zd accepted_before=%ld accepted_after=%ld %s\n", wrote, before, after, ok ? "OK" : "BAD");
    if (!ok)
        ++failures;

    printf("FUZZ_SUMMARY cases=%d failures=%d\n", cases, failures);
    return failures ? 1 : 0;
}
