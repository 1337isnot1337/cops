/* Synchronous PostToolUse feedback for one explicitly configured project and check. */
#define _XOPEN_SOURCE 700
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <fnmatch.h>
#include <jansson.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#define INPUT_LIMIT (4 * 1024 * 1024)
#define TAIL_LIMIT 512

static const char *field(json_t *object, const char *name) {
    return json_string_value(json_object_get(object, name));
}

static bool inside(const char *root, const char *path) {
    size_t n = strlen(root);
    return !strncmp(path, root, n) && (!path[n] || path[n] == '/');
}

static bool matches(const char *root, const char *cwd, const char *glob, const char *path) {
    if (!path || !*path) return false;
    char joined[PATH_MAX], resolved[PATH_MAX];
    int n = *path == '/' ? snprintf(joined, sizeof(joined), "%s", path)
                         : snprintf(joined, sizeof(joined), "%s/%s", cwd, path);
    if (n < 0 || (size_t)n >= sizeof(joined)) return false;
    if (!realpath(joined, resolved)) {
        /* A successful deletion is still an edit. Resolve its parent directory. */
        char *name = strrchr(joined, '/');
        if (!name || !name[1]) return false;
        *name++ = 0;
        if (!strcmp(name, ".") || !strcmp(name, "..") || !realpath(joined, resolved)) return false;
        size_t len = strlen(resolved);
        if (len + 1 + strlen(name) >= sizeof(resolved)) return false;
        resolved[len++] = '/';
        strcpy(resolved + len, name);
    }
    return inside(root, resolved) && resolved[strlen(root)] == '/' &&
           fnmatch(glob, resolved + strlen(root) + 1, 0) == 0;
}

static bool relevant(json_t *event, const char *root, const char *glob) {
    const char *kind = field(event, "hook_event_name"), *tool = field(event, "tool_name");
    const char *directory = field(event, "cwd");
    char cwd[PATH_MAX];
    if (!kind || strcmp(kind, "PostToolUse") || !tool || !directory ||
        *directory != '/' || !realpath(directory, cwd) || !inside(root, cwd)) return false;
    json_t *reply = json_object_get(event, "tool_response");
    if (!strcmp(tool, "Write") || !strcmp(tool, "Edit")) {
        const char *path = field(reply, "filePath");
        const char *request_path = field(json_object_get(event, "tool_input"), "file_path");
        if (!path || !request_path || strcmp(path, request_path) ||
            json_object_get(reply, "error") || json_is_true(json_object_get(reply, "isError"))) return false;
        if (!strcmp(tool, "Write")) {
            const char *type = field(reply, "type"), *content = field(reply, "content");
            const char *original = field(reply, "originalFile");
            if (!type || (strcmp(type, "create") && strcmp(type, "update")) || !content ||
                (original && !strcmp(original, content))) return false;
        } else if (!json_array_size(json_object_get(reply, "structuredPatch"))) return false;
        return matches(root, cwd, glob, path);
    }
    if (strcmp(tool, "apply_patch")) return false;
    const char *result = json_string_value(reply);
    const char *success = "\nOutput:\nSuccess. Updated the following files:\n";
    if (!result || strncmp(result, "Exit code: 0\n", 13)) return false;
    const char *line = strstr(result, success);
    if (!line) return false;
    line += strlen(success);
    while (*line) {
        const char *end = strchr(line, '\n');
        size_t len = end ? (size_t)(end - line) : strlen(line);
        if (len > 2 && len - 2 < PATH_MAX && strchr("AMD", line[0]) && line[1] == ' ') {
            char name[PATH_MAX];
            memcpy(name, line + 2, len - 2);
            name[len - 2] = 0;
            if (matches(root, cwd, glob, name)) return true;
        }
        if (!end) break;
        line = end + 1;
    }
    /* The Codex success list names only the destination when a file moves. */
    const char *patch = field(json_object_get(event, "tool_input"), "command");
    const char *update = "\n*** Update File: ";
    while (patch && (patch = strstr(patch, update))) {
        patch += strlen(update);
        const char *end = strchr(patch, '\n');
        if (!end) break;
        size_t len = (size_t)(end - patch);
        if (len && len < PATH_MAX && !strncmp(end, "\n*** Move to: ", 14)) {
            char old[PATH_MAX];
            memcpy(old, patch, len);
            old[len] = 0;
            if (matches(root, cwd, glob, old)) return true;
        }
        patch = end;
    }
    return false;
}

static long long millis(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (long long)t.tv_sec * 1000 + t.tv_nsec / 1000000;
}

static void tail_append(char *tail, size_t *len, const char *buf, size_t n) {
    if (n >= TAIL_LIMIT) {
        memcpy(tail, buf + n - TAIL_LIMIT, TAIL_LIMIT);
        *len = TAIL_LIMIT;
        return;
    }
    if (*len + n > TAIL_LIMIT) {
        size_t keep = TAIL_LIMIT - n;
        memmove(tail, tail + *len - keep, keep);
        *len = keep;
    }
    memcpy(tail + *len, buf, n);
    *len += n;
}

/* Return a compact diagnostic without changing the original tool result/exit. */
static bool check(const char *root, const char *executable, char **argv, unsigned timeout, const char *label,
                  char *message, size_t capacity) {
    int pipefd[2];
    if (pipe(pipefd)) return false;
    pid_t pid = fork();
    if (pid < 0) { close(pipefd[0]); close(pipefd[1]); return false; }
    if (!pid) {
        setpgid(0, 0);
        close(pipefd[0]);
        int input = open("/dev/null", O_RDONLY);
        if (input < 0 || dup2(input, 0) < 0 || dup2(pipefd[1], 1) < 0 ||
            dup2(pipefd[1], 2) < 0 || chdir(root)) _exit(126);
        close(input);
        close(pipefd[1]);
        execv(executable, argv);
        _exit(126);
    }
    setpgid(pid, pid);
    close(pipefd[1]);
    int fd = pipefd[0], status = 0;
    long long deadline = millis() + timeout * 1000LL;
    size_t len = 0;
    char tail[TAIL_LIMIT + 1];
    bool done = false, expired = false;
    while (!done || fd >= 0) {
        if (!done) done = waitpid(pid, &status, WNOHANG) == pid;
        if (done && fd < 0) break;
        long long left = deadline - millis();
        if (left <= 0) { expired = true; break; }
        struct pollfd f = {.fd = fd, .events = POLLIN};
        int ready = poll(&f, 1, (int)(fd < 0 && left > 2 ? 2 : left));
        if (ready < 0 && errno == EINTR) continue;
        if (ready < 0) { expired = true; break; }
        if (ready > 0) {
            char buf[4096];
            ssize_t n = read(fd, buf, sizeof(buf));
            if (n > 0) tail_append(tail, &len, buf, (size_t)n);
            else if (n == 0 || errno != EINTR) { close(fd); fd = -1; }
        }
    }
    if (fd >= 0) close(fd);
    if (expired) kill(-pid, SIGKILL);
    if (!done) while (waitpid(pid, &status, 0) < 0 && errno == EINTR) {}
    if (expired) { snprintf(message, capacity, "%s timeout", label); return true; }
    while (len && isspace((unsigned char)tail[len - 1])) --len;
    for (size_t i = 0; i < len; ++i)
        if ((unsigned char)tail[i] < 32 && tail[i] != '\n' && tail[i] != '\t') tail[i] = ' ';
    tail[len] = 0;
    if (WIFEXITED(status) && !WEXITSTATUS(status)) {
        const char *last = strrchr(tail, '\n');
        last = last ? last + 1 : tail;
        size_t digits = strspn(last, "0123456789");
        if (digits && digits <= 7 && !strncmp(last + digits, " passed", 7))
            snprintf(message, capacity, "%s ok %.*s", label, (int)digits, last);
        else
            snprintf(message, capacity, "%s ok", label);
    } else {
        int exitcode = WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
        snprintf(message, capacity, "%s %d%s%s", label, exitcode, len ? ": " : "", tail);
    }
    return true;
}

int main(int argc, char **argv) {
    const char *path = NULL, *glob = NULL, *label = "check";
    unsigned timeout = 5;
    int i = 1;
    for (; i < argc && strcmp(argv[i], "--"); i += 2) {
        if (i + 1 == argc) return 0;
        const char *v = argv[i + 1];
        if (!strcmp(argv[i], "--root")) path = v;
        else if (!strcmp(argv[i], "--glob")) glob = v;
        else if (!strcmp(argv[i], "--label")) label = v;
        else if (!strcmp(argv[i], "--timeout")) {
            if (!*v || strspn(v, "0123456789") != strlen(v) || strlen(v) > 2) return 0;
            timeout = (unsigned)atoi(v);
        } else return 0;
    }
    char root[PATH_MAX], executable[PATH_MAX];
    if (++i >= argc || !path || *path != '/' || !glob || !*glob || !timeout || timeout > 30 ||
        !*label || strlen(label) > 40 || *argv[i] != '/' || !realpath(path, root) || !strcmp(root, "/") ||
        !realpath(argv[i], executable) || inside(root, executable) || access(executable, X_OK)) return 0;
    for (const unsigned char *p = (const unsigned char *)label; *p; ++p)
        if (!isalnum(*p) && !strchr("-_.", *p)) return 0;
    char *buf = malloc(INPUT_LIMIT + 1);
    if (!buf) return 0;
    size_t n = fread(buf, 1, INPUT_LIMIT + 1, stdin);
    json_t *event = n > INPUT_LIMIT || ferror(stdin) ? NULL : json_loadb(buf, n, JSON_REJECT_DUPLICATES, NULL);
    free(buf);
    char msg[TAIL_LIMIT + 100];
    if (relevant(event, root, glob) && check(root, executable, argv + i, timeout, label, msg, sizeof(msg))) {
        json_t *result = json_pack("{s:{s:s,s:s}}", "hookSpecificOutput", "hookEventName",
                                   "PostToolUse", "additionalContext", msg);
        if (!result) {
            for (unsigned char *p = (unsigned char *)msg; *p; ++p) if (*p >= 128) *p = '?';
            result = json_pack("{s:{s:s,s:s}}", "hookSpecificOutput", "hookEventName",
                               "PostToolUse", "additionalContext", msg);
        }
        if (result) { json_dumpf(result, stdout, JSON_COMPACT); putchar('\n'); json_decref(result); }
    }
    json_decref(event);
    return 0;
}
