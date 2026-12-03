#include <dirent.h>
#include <poll.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>

struct capture {
    int out_fd, err_fd, status;
};

static void capture_close(struct capture *c) {
    if (c->out_fd >= 0) close(c->out_fd);
    if (c->err_fd >= 0) close(c->err_fd);
    c->out_fd = c->err_fd = -1;
}

static bool py_printable_point(unsigned point) {
    size_t lo = 0, hi = COUNT(printable_ranges);
    while (lo < hi) {
        size_t mid = lo + (hi - lo) / 2;
        if (point < printable_ranges[mid][0]) hi = mid;
        else if (point > printable_ranges[mid][1]) lo = mid + 1;
        else return true;
    }
    return false;
}

/* Decode a filesystem argument with surrogateescape, as Python does on Linux. */
static unsigned path_point(const unsigned char **cursor) {
    const unsigned char *s = *cursor;
    unsigned first = *s++, point;
    *cursor = s;
    if (first < 128) return first;
    unsigned length = first >= 0xf0 ? 3 : first >= 0xe0 ? 2 : 1;
    point = first & (0x7f >> (length + 1));
    if (first < 0xc2 || first > 0xf4) return 0xdc00 + first;
    for (unsigned i = 0; i < length; ++i) {
        if ((s[i] & 0xc0) != 0x80) return 0xdc00 + first;
        point = (point << 6) | (s[i] & 0x3f);
    }
    if ((length == 2 && point < 0x800) || (length == 3 && point < 0x10000) ||
        (point >= 0xd800 && point <= 0xdfff) || point > 0x10ffff)
        return 0xdc00 + first;
    *cursor = s + length;
    return point;
}

static inline bool py_printable(const char *text) {
    const unsigned char *s = (const unsigned char *)text;
    while (*s)
        if (!py_printable_point(path_point(&s))) return false;
    return true;
}

static int capture_timeout(const char *const argv[], double seconds) {
    fputs("cops: Command '[", stderr);
    for (size_t i = 0; argv[i]; ++i) {
        const unsigned char *s = (const unsigned char *)argv[i];
        int quote = strchr(argv[i], 39) && !strchr(argv[i], 34) ? 34 : 39;
        if (i) fputs(", ", stderr);
        fputc(quote, stderr);
        while (*s) {
            const unsigned char *start = s;
            unsigned point = path_point(&s);
            if (point == (unsigned)quote || point == 92) {
                fputc(92, stderr);
                fputc((int)point, stderr);
            } else if (point == 9 || point == 10 || point == 13) {
                fputc(92, stderr);
                fputc(point == 9 ? 't' : point == 10 ? 'n' : 'r', stderr);
            } else if (py_printable_point(point)) {
                fwrite(start, 1, (size_t)(s - start), stderr);
            } else {
                fputc(92, stderr);
                fprintf(stderr, point < 256 ? "x%02x" : point < 65536 ? "u%04x" : "U%08x", point);
            }
        }
        fputc(quote, stderr);
    }
    fprintf(stderr, "]' timed out after %.12g seconds\n", seconds);
    return 124;
}

static int64_t clock_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

/* Anonymous files allow binary, seekable results without holding a large listing in the heap. */
static int capture_file(void) {
    FILE *file = tmpfile();
    if (!file) return -1;
    int fd = fcntl(fileno(file), F_DUPFD_CLOEXEC, 3);
    fclose(file);
    return fd;
}

static bool capture_block(int fd, const char *data, size_t size) {
    while (size) {
        ssize_t n = write(fd, data, size);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return false;
        data += n;
        size -= (size_t)n;
    }
    return true;
}

/* Preserve the exec-error pipe until exec, and match subprocess' close_fds=True. */
static bool capture_cloexec(void) {
#if defined(SYS_close_range) && defined(CLOSE_RANGE_CLOEXEC)
    if (!syscall(SYS_close_range, 3u, UINT_MAX, CLOSE_RANGE_CLOEXEC)) return true;
#endif
    DIR *fds = opendir("/proc/self/fd");
    if (!fds) return false;
    bool ok = true;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(fds);
        if (!entry) {
            ok = errno == 0;
            break;
        }
        if (entry->d_name[0] == '.') continue;
        int fd = atoi(entry->d_name);
        if (fd > STDERR_FILENO && fcntl(fd, F_SETFD, FD_CLOEXEC) < 0) {
            ok = false;
            break;
        }
    }
    closedir(fds);
    return ok;
}

/* Search PATH with execv directly. execvp would reinterpret ENOEXEC through a shell. */
static void capture_exec(const char *const argv[]) {
    if (!capture_cloexec() || signal(SIGPIPE, SIG_DFL) == SIG_ERR ||
        signal(SIGXFSZ, SIG_DFL) == SIG_ERR) return;
    if (strchr(argv[0], '/')) {
        execv(argv[0], (char *const *)argv);
        return;
    }
    const char *path = getenv("PATH");
    if (!path) path = "/bin:/usr/bin";
    for (;;) {
        size_t len = strcspn(path, ":");
        if (!len) {
            execv(argv[0], (char *const *)argv);
        } else if (len < PATH_MAX) {
            char file[PATH_MAX];
            int n = snprintf(file, sizeof(file), "%.*s/%s", (int)len, path, argv[0]);
            if (n > 0 && (size_t)n < sizeof(file)) execv(file, (char *const *)argv);
        }
        if (!path[len]) break;
        path += len + 1;
    }
}

/* Zero means the command ran, including nonzero exits. DEFER means setup/exec failed.
 * Drain both pipes to EOF under the same deadline, including inherited writer fds. */
static int capture_argv_input(const char *const argv[], const char *cwd, bool git_no_locks,
                              int timeout_ms, int input_fd, struct capture *c) {
    *c = (struct capture){.out_fd = capture_file(), .err_fd = capture_file()};
    int pipes[3][2] = {{-1, -1}, {-1, -1}, {-1, -1}};
    int result = DEFER, pidfd = -1, status = 0;
    pid_t child = -1;
    bool reaped = false;
    if (c->out_fd < 0 || c->err_fd < 0) goto done;
    for (size_t i = 0; i < COUNT(pipes); ++i) {
        if (pipe2(pipes[i], O_CLOEXEC) < 0) goto done;
        /* Keep the child mappings valid even if the caller closed a standard descriptor. */
        for (size_t j = 0; j < 2; ++j) {
            if (pipes[i][j] > STDERR_FILENO) continue;
            int fd = fcntl(pipes[i][j], F_DUPFD_CLOEXEC, 3);
            if (fd < 0) goto done;
            close(pipes[i][j]);
            pipes[i][j] = fd;
        }
    }

    int64_t deadline = clock_ms() + timeout_ms;
    child = fork();
    if (child < 0) goto done;
    if (!child) {
        if ((input_fd < 0 || dup2(input_fd, STDIN_FILENO) >= 0) &&
            dup2(pipes[0][1], STDOUT_FILENO) >= 0 && dup2(pipes[1][1], STDERR_FILENO) >= 0 &&
            (!cwd || chdir(cwd) == 0) && (!git_no_locks || setenv("GIT_OPTIONAL_LOCKS", "0", 1) == 0))
            capture_exec(argv);
        char failed = 1;
        while (write(pipes[2][1], &failed, 1) < 0 && errno == EINTR) {}
        _exit(127);
    }
    for (size_t i = 0; i < COUNT(pipes); ++i) {
        close(pipes[i][1]);
        pipes[i][1] = -1;
    }
#ifdef SYS_pidfd_open
    pidfd = (int)syscall(SYS_pidfd_open, child, 0);
#endif
    while (!reaped || pipes[0][0] >= 0 || pipes[1][0] >= 0) {
        if (!reaped) {
            pid_t ended = waitpid(child, &status, WNOHANG);
            if (ended < 0 && errno != EINTR) goto done;
            reaped = ended == child;
        }
        if (reaped && pipes[0][0] < 0 && pipes[1][0] < 0) break;
        int64_t left = deadline - clock_ms();
        if (timeout_ms >= 0 && left <= 0) {
            result = 124;
            goto done;
        }
        struct pollfd fds[] = {{pipes[0][0], POLLIN, 0}, {pipes[1][0], POLLIN, 0},
                               {reaped ? -1 : pidfd, POLLIN, 0}};
        int delay = (pidfd < 0 && pipes[0][0] < 0 && pipes[1][0] < 0) ? 1 : timeout_ms < 0 ? -1 : (int)left;
        if (poll(fds, COUNT(fds), delay) < 0) {
            if (errno == EINTR) continue;
            goto done;
        }
        for (size_t i = 0; i < 2; ++i) {
            if (!fds[i].revents) continue;
            char bytes[16384];
            ssize_t n = read(fds[i].fd, bytes, sizeof(bytes));
            if (n < 0 && errno == EINTR) continue;
            if (n < 0 || (n && !capture_block(i ? c->err_fd : c->out_fd, bytes, (size_t)n))) goto done;
            if (!n) {
                close(pipes[i][0]);
                pipes[i][0] = -1;
            }
        }
    }
    char failed;
    ssize_t n;
    do { n = read(pipes[2][0], &failed, 1); } while (n < 0 && errno == EINTR);
    if (n || lseek(c->out_fd, 0, SEEK_SET) < 0 || lseek(c->err_fd, 0, SEEK_SET) < 0) goto done;
    c->status = WIFEXITED(status) ? WEXITSTATUS(status) : -WTERMSIG(status);
    result = 0;
done:
    if (child > 0 && !reaped) {
        kill(child, SIGKILL);
        while (waitpid(child, &status, 0) < 0 && errno == EINTR) {}
    }
    if (pidfd >= 0) close(pidfd);
    for (size_t i = 0; i < COUNT(pipes); ++i)
        for (size_t j = 0; j < 2; ++j)
            if (pipes[i][j] >= 0) close(pipes[i][j]);
    if (result) capture_close(c);
    return result;
}

static int capture_argv(const char *const argv[], const char *cwd, bool git_no_locks,
                        int timeout_ms, struct capture *c) {
    return capture_argv_input(argv, cwd, git_no_locks, timeout_ms, -1, c);
}
