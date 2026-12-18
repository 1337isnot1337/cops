#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <limits.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

/* Pack consecutive context ranges or sparse numbered matches. Each header
 * describes exactly how many following lines belong to that group. */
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

/* In --paths, let rg observe a closed reader and return its own exit status. */
static volatile sig_atomic_t closed_pipe;

static void path_pipe_closed(int signo) {
    (void)signo;
    closed_pipe = 1;
}

static void write_bytes(const char *p, size_t n) {
    if (!closed_pipe && fwrite(p, 1, n, stdout) != n && !closed_pipe) exit(2);
}

static void literal(const char *p, size_t n) {
    if (n >= 2 && !memcmp(p, "@@", 2)) write_bytes("@", 1);
    write_bytes(p, n);
}

static void flush_paths(struct group *g, size_t prefix);

static void flush(struct group *g, bool only_matches) {
    if (!g->size) return;
    struct row *first = g->rows, *last = g->rows + g->size - 1;
    if (last->num - first->num != g->size - 1) {
        /* Sparse matches share "path:" and keep a line number after each gap. */
        flush_paths(g, first->path + 1);
        return;
    }
    char header[1024];
    int len = snprintf(header, sizeof(header), "@@%u-%u:%s", first->num, last->num, only_matches ? "*" : "");
    bool have_match = false;
    size_t prefixes = 0;
    for (size_t i = 0; i < g->size; ++i) {
        struct row *r = &g->rows[i];
        prefixes += r->body;
        if (!only_matches && r->sep == ':') {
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
    bool only_matches = true;
    while ((length = getline(&data, &cap, input)) >= 0) {
        struct row row = {.data = data, .length = (size_t)length};
        /* A final "file:17:" has no bytes to stand for its body in a range. */
        bool numbered = length <= 65536 && parse(&row) && row.body < row.length;
        if (g.size) {
            struct row *last = &g.rows[g.size - 1];
            bool adjacent = last->num - g.rows[0].num == g.size - 1 &&
                            last->num < UINT_MAX && row.num == last->num + 1;
            bool sparse = only_matches && row.path && row.sep == ':' && row.num > last->num;
            if (!numbered || g.size == 64 || g.bytes + row.length > 65536 ||
                row.path != last->path || memcmp(data, last->data, row.path) ||
                (!adjacent && !sparse))
                flush(&g, only_matches);
        }
        if (!numbered) literal(data, row.length);
        else {
            only_matches = (!g.size || only_matches) && row.sep == ':';
            g.rows[g.size++] = row;
            g.bytes += row.length;
            data = NULL;
            cap = 0;
        }
    }
    free(data);
    flush(&g, only_matches);
    return ferror(input) || fflush(stdout) ? 2 : 0;
}

/* A directory prefix ends in '/', a numbered match prefix ends in ':'. */
static void flush_paths(struct group *g, size_t prefix) {
    char header[32];
    size_t length = (size_t)snprintf(header, sizeof(header), "@@%zu\t", g->size);
    bool packed = (g->size - 1) * prefix >= length + 1 + 8;
    if (packed) {
        write_bytes(header, length);
        write_bytes(g->rows[0].data, prefix);
        write_bytes("\n", 1);
    }
    for (size_t i = 0; i < g->size; ++i) {
        struct row *row = &g->rows[i];
        if (packed) {
            /* A bare ':' continues the previous hit on the next line. */
            size_t skip = i && row->num && row->num == g->rows[i - 1].num + 1 ? row->body - 1 : prefix;
            write_bytes(row->data + skip, row->length - skip);
        } else literal(row->data, row->length);
        free(row->data);
    }
    g->size = g->bytes = 0;
}

static void literal_lines(const char *data, size_t n) {
    while (n) {
        const char *lf = memchr(data, '\n', n);
        size_t length = lf ? (size_t)(lf - data) + 1 : n;
        literal(data, length);
        data += length;
        n -= length;
    }
}

/* The explicit LF filter also accepts arbitrary non-path lines. Bound their
 * memory use and leave records too long for a frame as escaped literals. */
static size_t line_piece(FILE *input, char *buf, size_t size, int first) {
    size_t n = 0;
    while (first != EOF) {
        buf[n++] = (char)first;
        if (first == '\n' || n == size) break;
        first = getc_unlocked(input);
    }
    return n;
}

static void copy_line(FILE *input, int first) {
    char buf[8192];
    while (first != EOF && !closed_pipe) {
        size_t n = line_piece(input, buf, sizeof(buf), first);
        write_bytes(buf, n);
        if (n < sizeof(buf) || buf[n - 1] == '\n') break;
        first = getc_unlocked(input);
    }
}

static int path_record(struct group *g, char *data, size_t n, bool complete) {
    size_t prefix = 0;
    if (complete && n <= 65536) {
        for (size_t i = 0; i + 1 < n; ++i) {
            unsigned char c = (unsigned char)data[i];
            if (c < 32 || c == 127) { prefix = 0; break; }
            if (c == '/') prefix = i + 1;
        }
        if (prefix + 1 == n) prefix = 0;
    }
    if (g->size && (!prefix || g->size == 64 || g->bytes + n > 65536 ||
                    g->rows[0].path != prefix || memcmp(g->rows[0].data, data, prefix)))
        flush_paths(g, g->rows[0].path);
    if (!prefix) {
        literal_lines(data, n);
    } else {
        char *copy = malloc(n);
        if (!copy) return 2;
        memcpy(copy, data, n);
        g->rows[g->size++] = (struct row){.data = copy, .length = n, .path = prefix};
        g->bytes += n;
    }
    return 0;
}

static int pack_paths(FILE *input, bool line_mode) {
    struct group g = {0};
    int rc = 0;
    if (line_mode) {
        char buf[65536];
        size_t n;
        while (!closed_pipe && (n = line_piece(input, buf, sizeof(buf), getc_unlocked(input)))) {
            bool complete = buf[n - 1] == '\n';
            if ((rc = path_record(&g, buf, n, complete))) break;
            if (!complete && n == sizeof(buf) && !closed_pipe) copy_line(input, getc_unlocked(input));
        }
    } else {
        char *data = NULL;
        size_t capacity = 0;
        ssize_t count;
        while (!closed_pipe && (count = getdelim(&data, &capacity, '\0', input)) >= 0) {
            size_t n = (size_t)count;
            bool complete = n && data[n - 1] == '\0';
            if (complete) data[n - 1] = '\n';
            if ((rc = path_record(&g, data, n, complete))) break;
        }
        free(data);
    }
    if (g.size) flush_paths(&g, g.rows[0].path);
    int failed = ferror(input) || fflush(stdout);
    return rc || (failed && !closed_pipe) ? 2 : 0;
}

static int unpack_paths(FILE *input, unsigned count, const char *prefix, size_t n) {
    if (count < 2 || count > 64 || n < 2 || prefix[n - 1] != '\n')
        return 2;
    bool numbered = n >= 3 && prefix[n - 2] == ':';
    if (!numbered && prefix[n - 2] != '/') return 2;
    unsigned previous = 0;
    size_t bytes = 0;
    char *name = NULL;
    size_t capacity = 0;
    int rc = 0;
    for (unsigned k = 0; k < count; ++k) {
        ssize_t length = getline(&name, &capacity, input);
        if (length <= 1) { rc = 2; break; }
        char digits[16];
        size_t extra = 0;
        if (numbered) {
            size_t at = 0;
            unsigned line;
            if (name[0] == ':' && previous && previous < UINT_MAX) {
                line = previous + 1;
                extra = (size_t)snprintf(digits, sizeof(digits), "%u", line);
            } else line = number(name, (size_t)length, &at);
            bytes += n - 1 + extra + (size_t)length;
            if (bytes > 65536 || line <= previous || at == (size_t)length || name[at] != ':') {
                rc = 2;
                break;
            }
            previous = line;
        } else if (name[length - 1] != '\n' || memchr(name, '/', (size_t)length)) {
            rc = 2;
            break;
        }
        write_bytes(prefix, n - 1);
        if (extra) write_bytes(digits, extra);
        write_bytes(name, (size_t)length);
    }
    free(name);
    return rc;
}

#include "context_blocks.inc"
#include "context_ls.inc"

static int unpack(FILE *input) {
    char *data = NULL;
    size_t cap = 0;
    ssize_t length;
    int result = 0;
    int first;
    while ((first = getc_unlocked(input)) != EOF) {
        if (first != '@') { copy_line(input, first); continue; }
        int second = getc_unlocked(input);
        if (second != '@') {
            write_bytes("@", 1);
            copy_line(input, second);
            continue;
        }
        int third = getc_unlocked(input);
        if (third == '@') {
            write_bytes("@", 1);
            copy_line(input, third);
            continue;
        }
        if (third == 'L') {
            if ((result = unpack_ls(input))) break;
            continue;
        }
        if (third == '=') {
            char header[16];
            size_t at = 0, n = line_piece(input, header, sizeof(header), getc_unlocked(input));
            unsigned count = number(header, n, &at);
            if (at + 1 != n || header[at] != '\n' || unpack_blocks(input, count)) {
                result = 2;
                break;
            }
            continue;
        }
        if (third == EOF || ungetc(third, input) == EOF ||
            (length = getline(&data, &cap, input)) < 0) { result = 2; break; }
        size_t n = (size_t)length, i = 0;
        unsigned start = number(data, n, &i), end = 0;
        if (start && i < n && data[i] == '\t') {
            result = unpack_paths(input, start, data + i + 1, n - i - 1);
            if (result) break;
            continue;
        }
        if (start && i < n && data[i++] == '-') end = number(data, n, &i);
        if (!end || end < start || end - start >= 64 || i >= n || data[i++] != ':') { result = 2; break; }
        bool hits[64] = {0};
        if (i + 1 < n && data[i] == '*' && data[i + 1] == '\t') {
            for (unsigned k = 0; k <= end - start; ++k) hits[k] = true;
            ++i;
        }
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

/* Only filename-selection options are valid in this explicitly filename-only
 * mode. Keep mode switches such as --json and --null out of the child stream. */
static bool path_args(int argc, char **argv) {
    const char *with_value[] = {"-g", "--glob", "--iglob", "-t", "--type", "-T", "--type-not",
                                "--sort", "--sortr"};
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (!strcmp(arg, "--")) return true;
        if (*arg != '-') continue;
        if (!strcmp(arg, "--hidden") || !strcmp(arg, "--no-ignore") ||
            !strcmp(arg, "--follow") || !strcmp(arg, "-L")) continue;
        size_t length = strcspn(arg, "=");
        bool found = false;
        for (size_t j = 0; j < sizeof(with_value) / sizeof(with_value[0]); ++j) {
            size_t optlen = strlen(with_value[j]);
            if (strncmp(arg, with_value[j], optlen)) continue;
            if (optlen != length && !(optlen == 2 && arg[2])) continue;
            if (!arg[optlen] && ++i == argc) return false;
            found = true;
            break;
        }
        if (!found) return false;
    }
    return true;
}

/* posix_spawnp avoids copying the formatter's address space just to run rg.
 * execvp also accepts executable text files without a shebang. Preserve that
 * behavior for a shell wrapper on PATH or an explicit --exec command. */
static int start_child(char **cmd, const int ends[2], pid_t *child) {
    posix_spawn_file_actions_t io;
    if (posix_spawn_file_actions_init(&io)) return 2;
    int err = posix_spawn_file_actions_addclose(&io, ends[0]);
    if (!err) err = posix_spawn_file_actions_adddup2(&io, ends[1], STDOUT_FILENO);
    if (!err && ends[1] != STDOUT_FILENO) err = posix_spawn_file_actions_addclose(&io, ends[1]);
    if (err) {
        posix_spawn_file_actions_destroy(&io);
        return 2;
    }
    err = posix_spawnp(child, cmd[0], &io, NULL, cmd, environ);
    posix_spawn_file_actions_destroy(&io);
    if (!err) return 0;
    if (err != ENOEXEC) {
        errno = err;
        perror(cmd[0]);
        return err == ENOENT ? 127 : 126;
    }
    *child = fork();
    if (!*child) {
        close(ends[0]);
        if (dup2(ends[1], STDOUT_FILENO) < 0) _exit(2);
        if (ends[1] != STDOUT_FILENO) close(ends[1]);
        execvp(cmd[0], cmd);
        int code = errno == ENOENT ? 127 : 126;
        perror(cmd[0]);
        _exit(code);
    }
    return *child < 0 ? 2 : 0;
}

int main(int argc, char **argv) {
    const char *base = strrchr(argv[0], '/');
    base = base ? base + 1 : argv[0];
    bool help = argc == 2 && !strcmp(argv[1], "--help");
    if (!strcmp(base, "Decode")) {
        if (help) {
            puts("Decode < packed restores original bytes.");
            return 0;
        }
        if (argc == 1) return unpack(stdin);
        fputs("usage: Decode < packed\n", stderr);
        return 2;
    }
    bool run_ls = !strcmp(base, "List");
    const char *mode = run_ls ? "--ls" : (argc > 1 ? argv[1] : "");
    int first = 2;
    if (!strcmp(base, "Paths") || !strcmp(base, "Blocks")) {
        bool filenames = !strcmp(base, "Paths");
        if (help) {
            puts(filenames ? "Paths [CMD] packs filename lines (default stdin). Decode restores." :
                             "Blocks [CMD] folds repeated lines (default stdin). Decode restores.");
            return 0;
        }
        mode = filenames ? "--pack-paths" : "--blocks";
        first = 1;
    }
    if (argc == first && !strcmp(mode, "--pack")) return pack(stdin);
    if (argc == first && !strcmp(mode, "--unpack")) return unpack(stdin);
    bool paths = !strcmp(mode, "--paths");
    bool line_mode = !strcmp(mode, "---") || !strcmp(mode, "--pack-paths");
    bool blocks = !strcmp(mode, "----") || !strcmp(mode, "--blocks");
    bool listing = !strcmp(mode, "--ls");
    if (listing && !run_ls && argc == first)
        return signal(SIGPIPE, path_pipe_closed) == SIG_ERR ? 2 : pack_ls(stdin);
    if (blocks && argc == first)
        return signal(SIGPIPE, path_pipe_closed) == SIG_ERR ? 2 : pack_blocks(stdin);
    if (line_mode && argc == first)
        return signal(SIGPIPE, path_pipe_closed) == SIG_ERR ? 2 : pack_paths(stdin, true);
    char **cmd;
    if (run_ls) {
        cmd = argv;
        cmd[0] = "ls";
    } else if (paths) {
        if (!path_args(argc - 2, argv + 2)) {
            fputs("g --paths accepts filename filters, sort options and paths\n", stderr);
            return 2;
        }
        cmd = calloc((size_t)argc + 3, sizeof(*cmd));
        if (!cmd) return 2;
        cmd[0] = "rg";
        cmd[1] = "--files";
        cmd[2] = "--null";
        cmd[3] = "--color=never";
        memcpy(cmd + 4, argv + 2, ((size_t)argc - 1) * sizeof(*cmd));
    } else if (listing || blocks || line_mode || !strcmp(mode, "--exec")) {
        if (argc <= first) return 2;
        cmd = argv + first;
    } else {
        cmd = argv;
        cmd[0] = "rg";
    }
    int ends[2];
    if (pipe(ends)) return 2;
    pid_t child;
    int started = start_child(cmd, ends, &child);
    if (paths) free(cmd);
    close(ends[1]);
    if (started) { close(ends[0]); return started; }
    FILE *in = fdopen(ends[0], "r");
    int rc = 2;
    if (in) {
        if ((!paths && !line_mode && !blocks && !listing) || signal(SIGPIPE, path_pipe_closed) != SIG_ERR) {
            if (listing) rc = pack_ls(in);
            else if (blocks) rc = pack_blocks(in);
            else rc = paths || line_mode ? pack_paths(in, line_mode) : pack(in);
        }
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
