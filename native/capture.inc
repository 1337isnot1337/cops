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

/* Zero means the command ran, including nonzero exits. DEFER means setup/exec failed.
 * Drain both pipes to EOF under the same deadline, including inherited writer fds. */
static int capture_argv(const char *const argv[], const char *cwd, bool git_no_locks,
                        int timeout_ms, struct capture *c) {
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
        if (dup2(pipes[0][1], STDOUT_FILENO) >= 0 && dup2(pipes[1][1], STDERR_FILENO) >= 0 &&
            (!cwd || chdir(cwd) == 0) && (!git_no_locks || setenv("GIT_OPTIONAL_LOCKS", "0", 1) == 0))
            execvp(argv[0], (char *const *)argv);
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
        if (left <= 0) {
            result = 124;
            goto done;
        }
        struct pollfd fds[] = {{pipes[0][0], POLLIN, 0}, {pipes[1][0], POLLIN, 0},
                               {reaped ? -1 : pidfd, POLLIN, 0}};
        int delay = (pidfd < 0 && pipes[0][0] < 0 && pipes[1][0] < 0) ? 1 : (int)left;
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
