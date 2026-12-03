/* Ask Git itself so worktrees, packed refs and SHA-256 repositories retain Git semantics. */
#include <poll.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>

static int64_t clock_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

static int git_scalar(int id, int argc, char **argv, bool json, struct output *out) {
    if (argc > (id >= 37 ? 1 : 0)) return DEFER;
    const char *ref = argc ? argv[0] : "HEAD";
    if (!*ref || *ref == '-' ||
        strspn(ref, "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._/@{}~^:-") !=
            strlen(ref))
        return DEFER;
    static const char *const labels[] = {"root", "branch", "upstream", "origin", "sha", "count"};
    const char *field = labels[id - 33];
    const char *cmd[8] = {"git"};
    switch (id) {
    case 33:
        cmd[1] = "rev-parse";
        cmd[2] = "--show-toplevel";
        break;
    case 34:
        cmd[1] = "branch";
        cmd[2] = "--show-current";
        break;
    case 35:
        cmd[1] = "rev-parse";
        cmd[2] = "--abbrev-ref";
        cmd[3] = "@{upstream}";
        break;
    case 36:
        cmd[1] = "remote";
        cmd[2] = "get-url";
        cmd[3] = "origin";
        break;
    case 37:
        cmd[1] = "rev-parse";
        cmd[2] = "--verify";
        cmd[3] = "--end-of-options";
        cmd[4] = ref;
        break;
    case 38:
        cmd[1] = "rev-list";
        cmd[2] = "--count";
        cmd[3] = "--end-of-options";
        cmd[4] = ref;
        cmd[5] = "--";
        break;
    default:
        return DEFER;
    }
    int fd = memfd_create("cops-out", MFD_CLOEXEC), err = memfd_create("cops-err", MFD_CLOEXEC);
    int result = DEFER;
    if (fd < 0 || err < 0) goto done;
    pid_t child = fork();
    if (child < 0) goto done;
    if (!child) {
        if (dup2(fd, STDOUT_FILENO) < 0 || dup2(err, STDERR_FILENO) < 0 ||
            setenv("GIT_OPTIONAL_LOCKS", "0", 1))
            _exit(127);
        execvp(cmd[0], (char *const *)cmd);
        _exit(127);
    }
    int status = 0;
    int pidfd = -1;
#ifdef SYS_pidfd_open
    pidfd = (int)syscall(SYS_pidfd_open, child, 0);
#endif
    int64_t deadline = clock_ms() + 30000;
    for (;;) {
        pid_t ended = waitpid(child, &status, WNOHANG);
        if (ended == child) break;
        if (ended < 0 && errno != EINTR) {
            if (pidfd >= 0) close(pidfd);
            goto done;
        }
        int64_t left = deadline - clock_ms();
        if (left <= 0) {
            kill(child, SIGKILL);
            while (waitpid(child, &status, 0) < 0 && errno == EINTR) {
            }
            if (pidfd >= 0) close(pidfd);
            fputs("cops: Command '[", stderr);
            for (size_t i = 0; cmd[i]; ++i)
                fprintf(stderr, "%s'%s'", i ? ", " : "", cmd[i]);
            fputs("]' timed out after 30 seconds\n", stderr);
            result = 124;
            goto done;
        }
        struct pollfd pfd = {pidfd, POLLIN, 0};
        poll(&pfd, 1, pidfd >= 0 ? (int)left : 1);
    }
    if (pidfd >= 0) close(pidfd);
    if (!WIFEXITED(status) || WEXITSTATUS(status) == 127) goto done;
    bool success = WEXITSTATUS(status) == 0;
    char value[TEXT_LIMIT + 2];
    ssize_t size = pread(success ? fd : err, value, sizeof(value) - 1, 0);
    if (size < 0 || size == (ssize_t)sizeof(value) - 1) goto done;
    value[size] = 0;
    if (!valid_utf8(value) || (size_t)size != strlen(value)) goto done;
    char *s = value;
    if (!success || id >= 37) {
        while (*s && isspace((unsigned char)*s))
            ++s;
        while (value + size > s && isspace((unsigned char)value[size - 1]))
            value[--size] = 0;
    } else if (size && value[size - 1] == '\n')
        value[--size] = 0;
    if (!success) {
        if (strlen(s) > 1200) goto done;
        fprintf(stderr, "cops: %s %s %s: %s\n", cmd[0], cmd[1], cmd[2], *s ? s : "command failed");
        result = 2;
        goto done;
    }
    if (id == 38 && (!*s || strspn(s, "0123456789") != strlen(s))) goto done;
    if (json) {
        append(out, "{\"%s\":", field);
        if (id == 38)
            append(out, "%s", s);
        else
            write_json_string(out, s);
        append(out, "}\n");
    } else if (id != 34 || *s)
        append(out, "%s\n", s);
    result = 0;
done:
    if (fd >= 0) close(fd);
    if (err >= 0) close(err);
    return result;
}
