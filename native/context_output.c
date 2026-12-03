#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <limits.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

/* Contiguous numbered output, as emitted by rg -n with context. A header
 * describes exactly how many following lines are literal source bytes. */
struct row {
    char *data;
    size_t length, path, body;
    unsigned num;
    char sep;
};
struct group {
    struct row rows[64];
    size_t size, bytes;
};

static unsigned number(const char *s, size_t length, size_t *at) {
    size_t i = *at;
    if (i >= length || s[i] < '1' || s[i] > '9') return 0;
    unsigned v = 0;
    while (i < length && s[i] >= '0' && s[i] <= '9') {
        unsigned digit = (unsigned)(s[i++] - '0');
        if (v > (UINT_MAX - digit) / 10) return 0;
        v = v * 10 + digit;
    }
    *at = i;
    return v;
}

static bool parse(struct row *r) {
    for (size_t i = 0; i < r->length; ++i) {
        if (i && r->data[i - 1] != '-' && r->data[i - 1] != ':') continue;
        size_t end = i;
        unsigned n = number(r->data, r->length, &end);
        if (!n || end == r->length) continue;
        char sep = r->data[end];
        if ((sep != ':' && sep != '-') || (i && (i == 1 || r->data[i - 1] != sep))) continue;
        r->num = n;
        r->sep = sep;
        r->path = i ? i - 1 : 0;
        r->body = end + 1;
        return true;
    }
    return false;
}

static void write_bytes(const char *p, size_t n) {
    if (fwrite(p, 1, n, stdout) != n) exit(2);
}

static void literal(const char *p, size_t n) {
    if (n >= 2 && !memcmp(p, "@@", 2)) write_bytes("@", 1);
    write_bytes(p, n);
}

static void flush(struct group *g) {
    if (!g->size) return;
    struct row *first = g->rows, *last = g->rows + g->size - 1;
    char header[1024];
    int len = snprintf(header, sizeof(header), "@@%u-%u:", first->num, last->num);
    bool have_match = false;
    size_t prefixes = 0;
    for (size_t i = 0; i < g->size; ++i) {
        struct row *r = &g->rows[i];
        prefixes += r->body;
        if (r->sep == ':') {
            len += snprintf(header + len, sizeof(header) - (size_t)len, "%s%u",
                            have_match ? "," : "", r->num);
            have_match = true;
        }
    }
    /* 64 decimal unsigned IDs, commas and the range fit in header. */
    bool packed = prefixes >= (size_t)len + 2 + first->path + 8;
    if (packed) {
        write_bytes(header, (size_t)len);
        write_bytes("\t", 1);
        write_bytes(first->data, first->path);
        write_bytes("\n", 1);
    }
    for (size_t i = 0; i < g->size; ++i) {
        struct row *r = &g->rows[i];
        if (packed) write_bytes(r->data + r->body, r->length - r->body);
        else literal(r->data, r->length);
        free(r->data);
    }
    g->size = g->bytes = 0;
}

static int pack(FILE *input) {
    char *data = NULL;
    size_t cap = 0;
    ssize_t length;
    struct group g = {0};
    while ((length = getline(&data, &cap, input)) >= 0) {
        struct row row = {.data = data, .length = (size_t)length};
        bool numbered = length <= 65536 && parse(&row);
        if (g.size) {
            struct row *last = &g.rows[g.size - 1];
            if (!numbered || g.size == 64 || g.bytes + row.length > 65536 ||
                row.path != last->path || memcmp(data, last->data, row.path) ||
                last->num == UINT_MAX || row.num != last->num + 1)
                flush(&g);
        }
        if (!numbered) literal(data, row.length);
        else {
            g.rows[g.size++] = row;
            g.bytes += row.length;
            data = NULL;
            cap = 0;
        }
    }
    free(data);
    flush(&g);
    return ferror(input) || fflush(stdout) ? 2 : 0;
}

static int unpack(FILE *input) {
    char *data = NULL;
    size_t cap = 0;
    ssize_t length;
    int result = 0;
    while ((length = getline(&data, &cap, input)) >= 0) {
        size_t n = (size_t)length;
        if (n < 2 || memcmp(data, "@@", 2)) { write_bytes(data, n); continue; }
        if (n > 2 && data[2] == '@') { write_bytes(data + 1, n - 1); continue; }
        size_t i = 2;
        unsigned start = number(data, n, &i), end = 0;
        if (start && i < n && data[i++] == '-') end = number(data, n, &i);
        if (!end || end < start || end - start >= 64 || i >= n || data[i++] != ':') { result = 2; break; }
        bool hits[64] = {0};
        while (i < n && data[i] != '\t') {
            unsigned hit = number(data, n, &i);
            if (hit < start || hit > end || i >= n) { result = 2; break; }
            hits[hit - start] = true;
            if (data[i] == '\t') break;
            if (data[i++] != ',') { result = 2; break; }
        }
        if (result || i >= n || data[i++] != '\t' || data[n - 1] != '\n') { result = 2; break; }
        size_t plen = n - 1 - i;
        char *path = malloc(plen ? plen : 1);
        if (!path) { result = 2; break; }
        memcpy(path, data + i, plen);
        for (unsigned k = 0; k <= end - start; ++k) {
            length = getline(&data, &cap, input);
            if (length < 0) { result = 2; break; }
            char sep = hits[k] ? ':' : '-';
            if (plen) { write_bytes(path, plen); write_bytes(&sep, 1); }
            if (printf("%u%c", start + k, sep) < 0) { result = 2; break; }
            write_bytes(data, (size_t)length);
        }
        free(path);
        if (result) break;
    }
    free(data);
    return result || ferror(input) || fflush(stdout) ? 2 : 0;
}

int main(int argc, char **argv) {
    if (argc == 2 && !strcmp(argv[1], "--pack")) return pack(stdin);
    if (argc == 2 && !strcmp(argv[1], "--unpack")) return unpack(stdin);
    char **cmd;
    if (argc >= 2 && !strcmp(argv[1], "--exec")) {
        if (argc < 3) return 2;
        cmd = argv + 2;
    } else {
        cmd = argv;
        cmd[0] = "rg";
    }
    int ends[2];
    if (pipe(ends)) return 2;
    pid_t child = fork();
    if (!child) {
        close(ends[0]);
        if (dup2(ends[1], STDOUT_FILENO) < 0) _exit(2);
        if (ends[1] != STDOUT_FILENO) close(ends[1]);
        execvp(cmd[0], cmd);
        int code = errno == ENOENT ? 127 : 126;
        perror(cmd[0]);
        _exit(code);
    }
    close(ends[1]);
    if (child < 0) { close(ends[0]); return 2; }
    FILE *in = fdopen(ends[0], "r");
    int rc = 2;
    if (in) {
        rc = pack(in);
        fclose(in);
    } else {
        close(ends[0]);
        kill(child, SIGTERM);
    }
    int status;
    while (waitpid(child, &status, 0) < 0) if (errno != EINTR) return 2;
    if (rc) return rc;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}
