/* Linux per-command measurements. Launch from this small process so that an
 * inherited Python high-water mark does not swamp the memory of short CLIs. */
#define _GNU_SOURCE
#include <errno.h>
#include <spawn.h>
#include <stdio.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static long long nanos(void) {
    struct timespec t;
    if (clock_gettime(CLOCK_MONOTONIC, &t)) _exit(125);
    return 1000000000LL * t.tv_sec + t.tv_nsec;
}

static long long usec(struct timeval t) {
    return 1000000LL * t.tv_sec + t.tv_usec;
}

int main(int argc, char **argv) {
    if (argc < 2) return 125;
    pid_t child;
    long long start = nanos();
    int error = posix_spawnp(&child, argv[1], NULL, NULL, argv + 1, environ);
    if (error) {
        errno = error;
        perror(argv[1]);
        return 125;
    }
    struct rusage usage;
    int status;
    pid_t result;
    do {
        result = wait4(child, &status, 0, &usage);
    } while (result < 0 && errno == EINTR);
    if (result < 0) return 125;
    long long elapsed = nanos() - start;
    fprintf(stderr, "\nCOPS-MEASURE %lld %lld %ld\n", elapsed / 1000,
            usec(usage.ru_utime) + usec(usage.ru_stime), usage.ru_maxrss);
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}
