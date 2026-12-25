#include <dirent.h>
#include <poll.h>
#include <spawn.h>
#include <sys/syscall.h>
#include <sys/wait.h>
#include <time.h>

struct capture {
    int out_fd, err_fd, status;
};

/* Optional consumers drain bounded summaries directly from the pipes.
 * Unspecified streams remain seekable as before. */
struct capture_sink {
    void *context;
    void (*out)(void *, const char *, size_t);
    void (*err)(void *, const char *, size_t);
    bool merged;
    size_t assignments;  /* Leading NAME=value arguments for the child only. */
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

/* The human-readable view escapes Unicode and DEL. Compact JSON uses
 * UTF-8 and escapes only surrogate bytes in undecodable filenames. */
static void render_path_bytes(struct output *out, const char *text, bool ascii_only) {
    const unsigned char *p = (const unsigned char *)text;
    while (*p && !out->overflow) {
        const unsigned char *start = p;
        while (*p && *p < 127) ++p;
        if (p > start) append(out, "%.*s", (int)(p - start), (const char *)start);
        if (!*p) break;
        start = p;
        unsigned point = path_point(&p);
        if (!ascii_only && (point < 0xdc80 || point > 0xdcff)) {
            append_bytes(out, (const char *)start, (size_t)(p - start));
            continue;
        }
        if (point >= 0x10000) {
            point -= 0x10000;
            append(out, "\\u%04x", 0xd800 | (point >> 10));
            point = 0xdc00 | (point & 0x3ff);
        }
        append(out, "\\u%04x", point);
    }
}

static void render_ascii_json(struct output *out, const char *text) {
    render_path_bytes(out, text, true);
}

static inline bool py_printable(const char *text) {
    const unsigned char *s = (const unsigned char *)text;
    while (*s) {
        if (*s >= 32 && *s < 127) ++s;
        else if (!py_printable_point(path_point(&s))) return false;
    }
    return true;
}

/* Quote a name that a list could confuse with another, or that could act on
 * a terminal. This matches path_text() in Python. */
static void write_path(struct output *out, const char *path) {
    if (*path != '"' && py_printable(path)) {
        append(out, "%s", path);
        return;
    }
    append(out, "\"");
    for (const unsigned char *p = (const unsigned char *)path; *p && !out->overflow;) {
        char text[5] = {0};
        const unsigned char *start = p;
        unsigned point = path_point(&p);
        memcpy(text, start, (size_t)(p - start));
        if (point < 127) write_json_body(out, text);
        else if (py_printable_point(point)) append(out, "%s", text);
        else render_ascii_json(out, text);
    }
    append(out, "\"");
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

static volatile sig_atomic_t job_interrupted;

static int64_t clock_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

/* Keep stdio's buffering for incremental Git reads. Bound each refill and
 * the wait after EOF by the same deadline, even if a writer stays open. */
struct capture_reader {
    int fd;
    int64_t deadline;
    bool expired;
};

static int capture_ready(int fd, int64_t deadline) {
    struct pollfd p = {fd, POLLIN, 0};
    for (;;) {
        int64_t left = deadline - clock_ms();
        if (left <= 0) return 0;
        int ready = poll(&p, 1, (int)left);
        if (ready >= 0 || errno != EINTR) return ready;
    }
}

static ssize_t capture_read(void *cookie, char *buf, size_t size) {
    struct capture_reader *r = cookie;
    for (;;) {
        int ready = capture_ready(r->fd, r->deadline);
        if (ready < 0) return -1;
        if (!ready) {
            r->expired = true;
            errno = ETIMEDOUT;
            return -1;
        }
        ssize_t n = read(r->fd, buf, size);
        if (n >= 0 || errno != EINTR) return n;
    }
}

static bool capture_reap(struct capture_reader *r, pid_t child, int *status) {
    close(r->fd);
    int pidfd = -1;
#ifdef SYS_pidfd_open
    pidfd = (int)syscall(SYS_pidfd_open, child, 0);
#endif
    while (!r->expired) {
        pid_t ended = waitpid(child, status, WNOHANG);
        if (ended == child || (ended < 0 && errno != EINTR)) {
            if (pidfd >= 0) close(pidfd);
            return ended == child;
        }
        if (pidfd < 0) {
            r->expired = clock_ms() >= r->deadline;
            if (!r->expired) poll(NULL, 0, 1);
        } else {
            int ready = capture_ready(pidfd, r->deadline);
            if (ready < 0) break;
            r->expired = !ready;
        }
    }
    if (pidfd >= 0) close(pidfd);
    kill(child, SIGKILL);
    while (waitpid(child, status, 0) < 0 && errno == EINTR) {}
    return false;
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

/* On recent glibc spawn can close inherited descriptors and report setup
 * failures directly. Retain execv's PATH search for unsupported cases,
 * including a non-executable format before the actual program in PATH. */
#if defined(__GLIBC__) && (__GLIBC__ > 2 || __GLIBC_MINOR__ >= 34) && !defined(COPS_NO_SPAWN)
#define COPS_SPAWN
static pid_t capture_spawn(const char *const argv[], bool git_no_locks, int in, int out, int err) {
    posix_spawn_file_actions_t actions;
    posix_spawnattr_t attr;
    if (posix_spawn_file_actions_init(&actions)) return -1;
    if (posix_spawnattr_init(&attr)) {
        posix_spawn_file_actions_destroy(&actions);
        return -1;
    }
    pid_t pid = -1;
    char **env = NULL;
    if (git_no_locks) {
        size_t n = 0;
        while (environ[n]) ++n;
        env = malloc((n + 2) * sizeof(*env));
        if (!env) goto done;
        n = 0;
        for (char **p = environ; *p; ++p)
            if (strncmp(*p, "GIT_OPTIONAL_LOCKS=", sizeof("GIT_OPTIONAL_LOCKS=") - 1)) env[n++] = *p;
        env[n++] = "GIT_OPTIONAL_LOCKS=0";
        env[n] = NULL;
    }
    sigset_t signals;
    sigemptyset(&signals);
    sigaddset(&signals, SIGPIPE);
    sigaddset(&signals, SIGXFSZ);
    if (posix_spawnattr_setsigdefault(&attr, &signals) ||
        posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGDEF) ||
        (in >= 0 && posix_spawn_file_actions_adddup2(&actions, in, STDIN_FILENO)) ||
        posix_spawn_file_actions_adddup2(&actions, out, STDOUT_FILENO) ||
        (err >= 0 && posix_spawn_file_actions_adddup2(&actions, err, STDERR_FILENO)) ||
        posix_spawn_file_actions_addclosefrom_np(&actions, 3) ||
        posix_spawnp(&pid, argv[0], &actions, &attr, (char *const *)argv, env ? env : environ))
        pid = -1;
done:
    free(env);
    posix_spawnattr_destroy(&attr);
    posix_spawn_file_actions_destroy(&actions);
    return pid;
}
#endif

/* A caller may have closed a standard descriptor. Keep the child mappings
 * above stderr until all of them have been installed. */
static int capture_fd(int fd) {
    if (fd < 0 || fd > STDERR_FILENO) return fd;
    int moved = fcntl(fd, F_DUPFD_CLOEXEC, 3);
    close(fd);
    return moved;
}

static bool capture_pipe(int fds[2]) {
    if (pipe2(fds, O_CLOEXEC)) return false;
    fds[0] = capture_fd(fds[0]);
    fds[1] = capture_fd(fds[1]);
    if (fds[0] >= 0 && fds[1] >= 0) return true;
    if (fds[0] >= 0) close(fds[0]);
    if (fds[1] >= 0) close(fds[1]);
    fds[0] = fds[1] = -1;
    return false;
}

static pid_t capture_launch_env(const char *const argv[], const char *cwd, bool git_no_locks,
                                int in, int out, int err, int failure[2], size_t assignments) {
#ifdef COPS_SPAWN
    /* spawnp would search the parent's PATH even when the child overrides it. */
    if (!cwd && !assignments) {
        pid_t pid = capture_spawn(argv, git_no_locks, in, out, err);
        if (pid > 0) return pid;
    }
#endif
    if (failure && !capture_pipe(failure)) return -1;
    pid_t pid = fork();
    if (pid) return pid;
    /* argv stays alive until exec or _exit. Only this child sees these values. */
    for (size_t i = 0; i < assignments; ++i)
        if (putenv((char *)argv[i])) goto failed;
    if ((in < 0 || dup2(in, STDIN_FILENO) >= 0) && dup2(out, STDOUT_FILENO) >= 0 &&
        (err < 0 || dup2(err, STDERR_FILENO) >= 0) && (!cwd || chdir(cwd) == 0) &&
        (!git_no_locks || setenv("GIT_OPTIONAL_LOCKS", "0", 1) == 0))
        capture_exec(argv + assignments);
failed:
    if (failure) {
        char failed = 1;
        while (write(failure[1], &failed, 1) < 0 && errno == EINTR) {}
    } else if (err < 0) fprintf(stderr, "cops: %s: %s\n", argv[assignments], strerror(errno));
    _exit(127);
}

static pid_t capture_launch(const char *const argv[], const char *cwd, bool git_no_locks,
                            int in, int out, int err, int failure[2]) {
    return capture_launch_env(argv, cwd, git_no_locks, in, out, err, failure, 0);
}

/* Zero means the command ran, including nonzero exits. DEFER means setup/exec failed.
 * Drain both pipes to EOF under the same deadline, including inherited writer fds. */
static int capture_argv_input(const char *const argv[], const char *cwd, bool git_no_locks,
                              int timeout_ms, int input_fd, const struct capture_sink *sink, struct capture *c) {
    bool merged = sink && sink->merged;
    bool output = !sink || !sink->out, error = !merged && (!sink || !sink->err);
    *c = (struct capture){.out_fd = output ? capture_file() : -1, .err_fd = error ? capture_file() : -1};
    int pipes[3][2] = {{-1, -1}, {-1, -1}, {-1, -1}};
    int result = DEFER, pidfd = -1, status = 0;
    pid_t child = -1;
    bool reaped = false;
    if ((output && c->out_fd < 0) || (error && c->err_fd < 0)) goto done;
    if (!capture_pipe(pipes[0]) || (!merged && !capture_pipe(pipes[1]))) goto done;

    int64_t deadline = clock_ms() + timeout_ms;
    child = capture_launch_env(argv, cwd, git_no_locks, input_fd, pipes[0][1], pipes[merged ? 0 : 1][1],
                               pipes[2], sink ? sink->assignments : 0);
    if (child < 0) goto done;
    for (size_t i = 0; i < COUNT(pipes); ++i) {
        if (pipes[i][1] >= 0) close(pipes[i][1]);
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
        if (job_interrupted) {
            result = 130;
            goto done;
        }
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
            if (n < 0) goto done;
            if (n && !i && !output) sink->out(sink->context, bytes, (size_t)n);
            else if (n && i && !error) sink->err(sink->context, bytes, (size_t)n);
            else if (n && !capture_block(i ? c->err_fd : c->out_fd, bytes, (size_t)n)) goto done;
            if (!n) {
                close(pipes[i][0]);
                pipes[i][0] = -1;
            }
        }
    }
    if (pipes[2][0] >= 0) {
        char failed;
        ssize_t n;
        do { n = read(pipes[2][0], &failed, 1); } while (n < 0 && errno == EINTR);
        if (n) goto done;
    }
    if ((output && lseek(c->out_fd, 0, SEEK_SET) < 0) || (error && lseek(c->err_fd, 0, SEEK_SET) < 0)) goto done;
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
    return capture_argv_input(argv, cwd, git_no_locks, timeout_ms, -1, NULL, c);
}

/* Match the system utilities' reference locale and restore it before fallback. */
static int capture_c_stream(const char *const argv[], int timeout_ms, const struct capture_sink *sink, struct capture *c) {
    const char *locale = getenv("LC_ALL");
    char *saved = locale ? strdup(locale) : NULL;
    if ((locale && !saved) || setenv("LC_ALL", "C", 1)) {
        free(saved);
        return DEFER;
    }
    int rc = capture_argv_input(argv, NULL, false, timeout_ms, -1, sink, c);
    int restored = saved ? setenv("LC_ALL", saved, 1) : unsetenv("LC_ALL");
    free(saved);
    if (restored) {
        if (!rc) capture_close(c);
        return DEFER;
    }
    return rc;
}

static int capture_c_locale(const char *const argv[], int timeout_ms, struct capture *c) {
    return capture_c_stream(argv, timeout_ms, NULL, c);
}
