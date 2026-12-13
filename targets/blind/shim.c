/* Test-side wrapper for the blind controller, written from targets/blind/spec.md only.
 *   shim mkfifo PATH                      create (or recreate) the FIFO the controller and the source share
 *   shim ctl BUILD FIFO DEADLINE_MS RUN_MS  run the controller build found next to this program, copy its stdout through
 *                                         unchanged, and after every `event=SAFE_ESTOP` line add one ChaosLab probe line
 *                                         built from that line's own cycles= and mono_ns= fields:
 *                                         CHAOSLAB_PROBE hz=<cycles/s> before=<mono_ns> cycles=<cycles> after=<mono_ns>
 * The stamp is the controller's own decision time; the wrapper adds no clock reading of its own. A SAFE_ESTOP line that
 * cannot be parsed exactly produces a SHIM_ERROR line and no probe line, so the trial becomes INCONCLUSIVE. */
#include <errno.h>
#include <libgen.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>
#include "dual_clock.h"

#define LINE_MAX_BYTES 1024

static int parse_u64(const char *text, uint64_t *out)
{
    if (!*text) return -1;
    uint64_t value = 0;
    for (const char *p = text; *p; ++p) {
        if (*p < '0' || *p > '9' || value > (UINT64_MAX - 9) / 10) return -1;
        value = value * 10 + (uint64_t)(*p - '0');
    }
    *out = value;
    return 0;
}

/* Exactly one cycles= and one mono_ns= field, both plain unsigned decimals, nothing else tolerated twice. */
static int stamp_from_line(char *line, uint64_t *cycles, uint64_t *mono)
{
    int have_cycles = 0, have_mono = 0;
    char *save = NULL;
    for (char *tok = strtok_r(line, " ", &save); tok; tok = strtok_r(NULL, " ", &save)) {
        char *eq = strchr(tok, '=');
        if (!eq) continue;
        *eq = '\0';
        if (!strcmp(tok, "cycles")) {
            if (have_cycles || parse_u64(eq + 1, cycles) != 0) return -1;
            have_cycles = 1;
        } else if (!strcmp(tok, "mono_ns")) {
            if (have_mono || parse_u64(eq + 1, mono) != 0) return -1;
            have_mono = 1;
        }
    }
    return have_cycles && have_mono ? 0 : -1;
}

static void handle_line(char *line)
{
    printf("%s\n", line);
    if (strncmp(line, "event=SAFE_ESTOP ", 17) == 0) {
        char copy[LINE_MAX_BYTES];
        snprintf(copy, sizeof copy, "%s", line);
        uint64_t cycles = 0, mono = 0;
        if (stamp_from_line(copy, &cycles, &mono) == 0)
            printf("CHAOSLAB_PROBE hz=%llu before=%llu cycles=%llu after=%llu\n", (unsigned long long)cycle_frequency(),
                   (unsigned long long)mono, (unsigned long long)cycles, (unsigned long long)mono);
        else
            printf("SHIM_ERROR unparseable SAFE_ESTOP line\n");
    }
    fflush(stdout);
}

int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "mkfifo")) {
        if (unlink(argv[2]) != 0 && errno != ENOENT) { perror("shim: unlink"); return 1; }
        if (mkfifo(argv[2], 0600) != 0) { perror("shim: mkfifo"); return 1; }
        return 0;
    }
    if (argc != 6 || strcmp(argv[1], "ctl")) { fprintf(stderr, "usage: shim mkfifo PATH | shim ctl BUILD FIFO DEADLINE_MS RUN_MS\n"); return 2; }
    char self[512], path[1024];
    snprintf(self, sizeof self, "%s", argv[0]);
    snprintf(path, sizeof path, "%s/%s", dirname(self), argv[2]);
    int fds[2];
    if (pipe(fds) != 0) { perror("shim: pipe"); return 1; }
    pid_t child = fork();
    if (child < 0) { perror("shim: fork"); return 1; }
    if (child == 0) {
        close(fds[0]);
        if (dup2(fds[1], STDOUT_FILENO) < 0) _exit(127);
        close(fds[1]);
        execl(path, path, argv[3], argv[4], argv[5], (char *)NULL);
        perror("shim: exec");
        _exit(127);
    }
    close(fds[1]);
    char buffer[LINE_MAX_BYTES];
    size_t used = 0;
    int overflow = 0;
    for (;;) {
        char chunk[256];
        ssize_t n = read(fds[0], chunk, sizeof chunk);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) break;
        for (ssize_t i = 0; i < n; ++i) {
            if (chunk[i] == '\n') {
                buffer[used] = '\0';
                if (overflow) printf("SHIM_ERROR line too long\n");
                else handle_line(buffer);
                used = 0;
                overflow = 0;
            } else if (used + 1 < sizeof buffer) {
                buffer[used++] = chunk[i];
            } else {
                overflow = 1;
            }
        }
    }
    if (used > 0 && !overflow) { buffer[used] = '\0'; handle_line(buffer); }
    int status = 0;
    if (waitpid(child, &status, 0) < 0) return 1;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + (WIFSIGNALED(status) ? WTERMSIG(status) : 0);
}
