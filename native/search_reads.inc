struct search_options {
    const char *pattern, *paths[64], *globs[64];
    size_t paths_count, globs_count;
    long limit;
    bool fixed, ignore_case, json, hidden;
};

static bool search_options(int argc, char **argv, struct search_options *o, bool match) {
    bool positional = false, paths_done = false;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (!positional && !strcmp(arg, "--")) {
            positional = true;
        } else if (!positional && arg[0] == '-' && arg[1]) {
            /* argparse's paths=* consumes only one contiguous group of operands. */
            if (o->paths_count) paths_done = true;
            if (!strcmp(arg, "--ignore-case")) o->ignore_case = true;
            else if (match && !strcmp(arg, "--fixed-strings")) o->fixed = true;
            else if (!strcmp(arg, "--hidden")) o->hidden = true;
            else if (!strcmp(arg, "--glob") || !strncmp(arg, "--glob=", 7)) {
                const char *value = arg + 6;
                if (*value) ++value;
                else if (++i < argc && (argv[i][0] != '-' || !argv[i][1])) value = argv[i];
                else return false;
                if (o->globs_count == COUNT(o->globs)) return false;
                o->globs[o->globs_count++] = value;
            }
            else if (!strcmp(arg, "--json")) o->json = true;
            else if (!strcmp(arg, "--limit")) {
                if (++i == argc || !positive(argv[i], &o->limit)) return false;
            } else if (!strncmp(arg, "--limit=", 8)) {
                if (!positive(arg + 8, &o->limit)) return false;
            } else {
                for (const char *p = arg + 1; *p; ++p) {
                    if (*p == 'i') o->ignore_case = true;
                    else if (match && *p == 'F') o->fixed = true;
                    else if (*p == 'g') {
                        const char *value = p + 1;
                        if (*value == '=') ++value;
                        else if (!*value) {
                            if (++i == argc || (argv[i][0] == '-' && argv[i][1])) return false;
                            value = argv[i];
                        }
                        if (o->globs_count == COUNT(o->globs)) return false;
                        o->globs[o->globs_count++] = value;
                        break;
                    }
                    else if (*p == 'n') {
                        const char *n = p + 1;
                        if (!*n && ++i < argc) n = argv[i];
                        if (!positive(n, &o->limit)) return false;
                        break;
                    } else return false;
                }
            }
        } else if (!o->pattern) {
            o->pattern = arg;
        } else {
            if (paths_done || o->paths_count == COUNT(o->paths)) return false;
            o->paths[o->paths_count++] = arg;
        }
    }
    if (!o->pattern && !match && (o->globs_count || o->hidden)) o->pattern = "";
    return o->pattern != NULL;
}

static size_t search_scope_args(const struct search_options *o, const char **cmd, size_t n) {
    if (o->hidden) cmd[n++] = "--hidden";
    for (size_t i = 0; i < o->globs_count; ++i) {
        cmd[n++] = "--glob";
        cmd[n++] = o->globs[i];
    }
    cmd[n++] = "--";
    for (size_t i = 0; i < o->paths_count; ++i) cmd[n++] = o->paths[i];
    return n;
}

#ifdef COPS_JANSSON
static int search_matches(const struct search_options *o, struct output *out) {
    const char *cmd[COUNT(o->paths) + 2 * COUNT(o->globs) + 11] = {"rg", "--no-config", "--json", "--line-number", "-e", o->pattern};
    size_t n = 6;
    if (o->fixed) cmd[n++] = "--fixed-strings";
    if (o->ignore_case) cmd[n++] = "--ignore-case";
    n = search_scope_args(o, cmd, n);
    bool single = false;
    for (size_t i = 0; i < o->paths_count; ++i) {
        struct stat st;
        if (stat(o->paths[i], &st) || !(S_ISDIR(st.st_mode) || S_ISREG(st.st_mode))) return DEFER;
        single = o->paths_count == 1 && S_ISREG(st.st_mode);
    }
    if (!o->paths_count) cmd[n] = ".";
    return text_search_stream(cmd, single, o->limit, o->json, out);
}
#endif

static int search_paths(int fd, bool json, struct output *out, long *terminators) {
    char bytes[TEXT_LIMIT + 1];
    struct stat st;
    if (fstat(fd, &st) || st.st_size < 0 || st.st_size > TEXT_LIMIT ||
        pread(fd, bytes, (size_t)st.st_size, 0) != st.st_size)
        return DEFER;
    bytes[st.st_size] = '\0';
    bool found = false;
    if (json) append(out, "{\"paths\":[");
    for (char *p = bytes; p < bytes + st.st_size;) {
        char *end = p + strlen(p);
        if (end < bytes + st.st_size) ++*terminators;
        if (*p) {
            if (!valid_utf8(p)) return DEFER;
            if (json && found) append(out, ",");
            if (json || !py_printable(p))
                write_json_string(out, p);
            else
                append(out, "%s", p);
            if (!json) append(out, "\n");
            found = true;
        }
        p = end + 1;
    }
    if (json) append(out, "]}\n");
    return found ? 0 : 1;
}

/* Pipe the walker into rg itself. Its regex, NUL records, global limit and
 * early termination matter when a directory contains more paths than requested. */
static int search_files(const struct search_options *o, struct output *out) {
    const char *walk[COUNT(o->paths) + 2 * COUNT(o->globs) + 6] = {"rg", "--files", "--null"};
    search_scope_args(o, walk, 3);
    char limit[32];
    snprintf(limit, sizeof(limit), "%ld", o->limit);
    const char *filter[] = {"rg", "--no-config", "--null-data", "--no-heading", "--no-filename",
                            "--no-line-number", "--color", "never", "--max-count", limit,
                            "-e", o->pattern, o->ignore_case ? "-i" : "-", o->ignore_case ? "-" : NULL, NULL};
    int errors = capture_file(), pipefd[2];
    if (errors < 0) return DEFER;
    if (pipe2(pipefd, O_CLOEXEC)) {
        close(errors);
        return DEFER;
    }
    pid_t child = -1;
    if (pipefd[0] > STDERR_FILENO && pipefd[1] > STDERR_FILENO) child = fork();
    if (!child) {
        if (dup2(pipefd[1], STDOUT_FILENO) >= 0 && dup2(errors, STDERR_FILENO) >= 0) capture_exec(walk);
        _exit(127);
    }
    close(pipefd[1]);
    int result = DEFER;
    if (child > 0) {
        struct capture c;
        result = capture_argv_input(filter, NULL, false, 30000, pipefd[0], &c);
        close(pipefd[0]);
        long terminators = 0;
        if (result == 0) {
            result = c.status == 0 || c.status == 1 ? search_paths(c.out_fd, o->json, out, &terminators) : DEFER;
            capture_close(&c);
        }
        bool cut = terminators >= o->limit || result == DEFER || result == 124;
        if (cut) kill(child, SIGTERM);
        int status = 0;
        pid_t ended;
        do {
            ended = waitpid(child, &status, 0);
        } while (ended < 0 && errno == EINTR);
        struct stat st;
        if (result == 124)
            result = capture_timeout(filter, 30);
        else if (ended != child || fstat(errors, &st) || st.st_size ||
                 !((WIFEXITED(status) && WEXITSTATUS(status) <= 1) ||
                   (cut && WIFSIGNALED(status) && (WTERMSIG(status) == SIGTERM || WTERMSIG(status) == SIGPIPE))))
            result = DEFER;
    } else close(pipefd[0]);
    close(errors);
    return result;
}

static int search_read(int id, int argc, char **argv, bool json, struct output *out) {
    struct search_options opts = {.limit = id == 10 ? 20 : 30, .json = json};
    if (!search_options(argc, argv, &opts, id == 10)) return DEFER;
#ifdef COPS_JANSSON
    if (id == 10) return search_matches(&opts, out);
#endif
    return search_files(&opts, out);
}
