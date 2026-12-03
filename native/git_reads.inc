/* Local Git projections. Keep byte delimiters until the output field is known. */
enum { GIT_READ_LIMIT = 65536 };

struct git_bytes {
    size_t len;
    char bytes[GIT_READ_LIMIT + 1];
};

static int git_collect(const char *const cmd[], struct git_bytes *data, bool timed) {
    struct capture c;
    int rc = capture_argv(cmd, NULL, true, timed ? 30000 : -1, &c);
    if (rc) return rc == 124 ? capture_timeout(cmd, 30) : rc;
    struct stat st;
    rc = DEFER;
    if (c.status == 0 && !fstat(c.out_fd, &st) && st.st_size >= 0 && st.st_size <= GIT_READ_LIMIT &&
        pread(c.out_fd, data->bytes, (size_t)st.st_size, 0) == st.st_size) {
        data->len = (size_t)st.st_size;
        data->bytes[data->len] = 0;
        rc = 0;
    }
    capture_close(&c);
    return rc;
}

static bool git_argument(const char *arg) {
    return *arg && *arg != '-' && valid_utf8(arg);
}

/* Advance through complete LF-delimited lines, retaining an unfinished line's count
   across reads. The caller writes the original bytes, including CR and NUL. */
static char *git_skip_lines(char *start, char *end, long *remaining) {
    while (start < end && *remaining) {
        char *lf = memchr(start, '\n', (size_t)(end - start));
        if (!lf) return end;
        start = lf + 1;
        --*remaining;
    }
    return start;
}

static int git_raw_lines(const char *blob, long first, long last) {
    int ends[2];
    if (pipe2(ends, O_CLOEXEC)) {
        perror("cops: pipe");
        return 2;
    }
    pid_t child = fork();
    if (child == 0) {
        close(ends[0]);
        if (dup2(ends[1], STDOUT_FILENO) < 0) _exit(126);
        close(ends[1]);
        signal(SIGPIPE, SIG_DFL);
        execlp("git", "git", "cat-file", "blob", blob, (char *)NULL);
        perror("cops: git");
        _exit(127);
    }
    close(ends[1]);
    if (child < 0) {
        perror("cops: fork");
        close(ends[0]);
        return 2;
    }
    signal(SIGPIPE, SIG_IGN);
    char buf[32768];
    long skip = first - 1, keep = last - first + 1;
    int error = 0;
    while (keep && !error) {
        ssize_t bytes = read(ends[0], buf, sizeof(buf));
        if (bytes < 0 && errno == EINTR) continue;
        if (bytes <= 0) {
            if (bytes < 0) error = errno;
            break;
        }
        char *start = git_skip_lines(buf, buf + bytes, &skip);
        char *end = git_skip_lines(start, buf + bytes, &keep);
        while (start < end) {
            ssize_t written = write(STDOUT_FILENO, start, (size_t)(end - start));
            if (written < 0 && errno == EINTR) continue;
            if (written <= 0) {
                error = written < 0 ? errno : EIO;
                break;
            }
            start += written;
        }
    }
    close(ends[0]);
    int status;
    pid_t ended;
    do ended = waitpid(child, &status, 0); while (ended < 0 && errno == EINTR);
    if (ended < 0) {
        perror("cops: waitpid");
        return 2;
    }
    if (error && error != EPIPE) {
        fprintf(stderr, "cops: raw Git lines: %s\n", strerror(error));
        return 2;
    }
    if ((!keep || error == EPIPE) && WIFSIGNALED(status) && WTERMSIG(status) == SIGPIPE) return 0;
    return WIFEXITED(status) && WEXITSTATUS(status) == 0 ? 0 : 2;
}

static int git_blob_lines(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    const char *words[3];
    int count = 0;
    bool numbered = false, raw = false;
    for (int i = 0; i < argc; ++i) {
        if (!strcmp(argv[i], "-n") || !strcmp(argv[i], "--number"))
            numbered = true;
        else if (!strcmp(argv[i], "-r") || !strcmp(argv[i], "--raw"))
            raw = true;
        else if (count == 3 || !git_argument(argv[i]))
            return DEFER;
        else
            words[count++] = argv[i];
    }
    long first, last;
    if (count != 3 || !strchr(words[0], ':') || !positive(words[1], &first) ||
        !positive(words[2], &last) || first > last)
        return DEFER;
    if (raw) {
        if (numbered || json) {
            fputs("cops: raw Git lines cannot be numbered or rendered as JSON\n", stderr);
            return 2;
        }
        return git_raw_lines(words[0], first, last);
    }

    /* Avoid capturing a whole large blob for a short slice. The backend streams those. */
    struct git_bytes data;
    const char *size_cmd[] = {"git", "cat-file", "-s", words[0], NULL};
    int rc = git_collect(size_cmd, &data, false);
    if (rc) return rc;
    char *end;
    unsigned long long size = strtoull(data.bytes, &end, 10);
    if (end == data.bytes || strcmp(end, "\n") || size > GIT_READ_LIMIT) return DEFER;
    const char *cmd[] = {"git", "cat-file", "blob", words[0], NULL};
    rc = git_collect(cmd, &data, false);
    if (rc) return rc;
    if (json) {
        append(out, "{\"blob\":");
        write_json_string(out, words[0]);
        append(out, ",\"first\":%ld,\"lines\":[", first);
    }
    char *p = data.bytes, *stop = p + data.len;
    for (long line = 1; p < stop && line <= last && !out->overflow; ++line) {
        char *lf = memchr(p, '\n', (size_t)(stop - p));
        char *next = lf ? lf + 1 : stop;
        if (line >= first) {
            if (lf) *lf = 0;
            if (strlen(p) != (size_t)((lf ? lf : stop) - p) || !valid_utf8(p)) return DEFER;
            if (json) {
                if (line != first) append(out, ",");
                write_json_string(out, p);
            } else {
                if (numbered) append(out, "%ld\t", line);
                append(out, "%s\n", p);
            }
        }
        p = next;
    }
    if (json) append(out, "]}\n");
    return 0;
}

static int git_commits(int id, int argc, char **argv, bool json, struct output *out) {
    bool last = id == 31, full = false, have_word = false;
    const char *ref = "HEAD";
    long limit = 5;
    for (int i = 0; i < argc; ++i) {
        if (last && !strcmp(argv[i], "--full")) {
            full = true;
        } else if (!last && !strcmp(argv[i], "--ref")) {
            if (++i == argc || !git_argument(argv[i])) return DEFER;
            ref = argv[i];
        } else {
            if (have_word || !git_argument(argv[i])) return DEFER;
            have_word = true;
            if (last) ref = argv[i];
            else if (!positive(argv[i], &limit)) return DEFER;
        }
    }
    char number[32];
    snprintf(number, sizeof(number), "%ld", limit);
    const char *cmd_last[] = {"git", "log", "-1", "--no-show-signature", "--no-notes",
        "--no-decorate", "--no-color", full ? "--format=%H%x00%s" : "--format=%h%x00%s",
        "--end-of-options", ref, "--", NULL};
    const char *cmd_history[] = {"git", "log", "-n", number, "--no-notes", "--no-show-signature",
        "--no-decorate", "--no-color", "--format=%h%x00%s", "--end-of-options", ref, "--", NULL};
    struct git_bytes data;
    int rc = git_collect(last ? cmd_last : cmd_history, &data, true);
    if (rc) return rc;
    if (last && !data.len) return DEFER;
    if (json && !last) append(out, "{\"commits\":[");
    char *p = data.bytes, *stop = p + data.len;
    while (p < stop && !out->overflow) {
        char *sep = memchr(p, 0, (size_t)(stop - p));
        if (!sep) return DEFER;
        char *subject = sep + 1;
        char *lf = memchr(subject, '\n', (size_t)(stop - subject));
        if (!lf || memchr(subject, 0, (size_t)(lf - subject))) return DEFER;
        *lf = 0;
        if (!valid_utf8(p) || !valid_utf8(subject)) return DEFER;
        if (json) {
            if (p != data.bytes) append(out, ",");
            append(out, "{\"sha\":");
            write_json_string(out, p);
            append(out, ",\"subject\":");
            write_json_string(out, subject);
            append(out, "}");
        } else {
            append(out, "%s %s\n", p, subject);
        }
        p = lf + 1;
        if (last && p != stop) return DEFER;
    }
    if (json) append(out, last ? "\n" : "]}\n");
    return 0;
}

static int git_changed_args(int argc, char **argv, const char **cmd,
                            char *filter_option, size_t filter_capacity) {
    const char *refs[2], *filter = NULL;
    int nrefs = 0;
    bool staged = false, end_refs = false;
    for (int i = 0; i < argc; ++i) {
        if (!strcmp(argv[i], "--staged")) {
            staged = true;
        } else if (!strcmp(argv[i], "--filter")) {
            if (++i == argc || *argv[i] == '-') return DEFER;
            filter = argv[i];
        } else {
            if (end_refs || nrefs == 2 || !git_argument(argv[i])) return DEFER;
            refs[nrefs++] = argv[i];
            continue;
        }
        if (nrefs) end_refs = true;
    }
    if (staged && nrefs > 1) return DEFER;
    int n = 6;
    if (staged) cmd[n++] = "--cached";
    if (filter && *filter) {
        int used = snprintf(filter_option, filter_capacity, "--diff-filter=%s", filter);
        if (used < 0 || (size_t)used >= filter_capacity) return DEFER;
        cmd[n++] = filter_option;
    }
    for (int i = 0; i < nrefs; ++i) cmd[n++] = refs[i];
    cmd[n] = "--";
    return 0;
}

static size_t git_dir_prefix(const char *p) {
    const char *slash = strrchr(p, '/');
    return slash ? (size_t)(slash - p + 1) : 0;
}

static bool git_display_path(struct output *out, const char *path) {
    if (!valid_utf8(path)) return false;
    if (py_printable(path))
        append(out, "%s", path);
    else
        write_json_string(out, path);
    return true;
}

static int git_paths_output(struct git_bytes *data, int id, bool json, struct output *out) {
    char *p = data->bytes, *stop = p + data->len;
    bool first = true;
    if (data->len && stop[-1] != 0) return DEFER;
    if (json) append(out, "{\"paths\":[");
    while (p < stop && !out->overflow) {
        char *next = p + strlen(p) + 1;
        if (id == 46) {
            if (strncmp(p, "worktree ", 9)) {
                p = next;
                continue;
            }
            p += 9;
        }
        if (json) {
            if (!valid_utf8(p)) return DEFER;
            if (!first) append(out, ",");
            write_json_string(out, p);
            first = false;
        } else {
            size_t dir = id == 32 ? git_dir_prefix(p) : 0;
            char *group_end = next;
            int members = 1;
            while (dir && group_end < stop && git_dir_prefix(group_end) == dir &&
                   !memcmp(p, group_end, dir)) {
                ++members;
                group_end += strlen(group_end) + 1;
            }
            if (members >= 3) {
                char saved = p[dir];
                p[dir] = 0;
                bool ok = git_display_path(out, p);
                p[dir] = saved;
                if (!ok) return DEFER;
                append(out, "\n");
            }
            while (p < group_end) {
                if (members >= 3) append(out, "\t");
                if (!git_display_path(out, p + (members >= 3 ? dir : 0))) return DEFER;
                append(out, "\n");
                p += strlen(p) + 1;
            }
            next = group_end;
        }
        p = next;
    }
    if (json) append(out, "]}\n");
    return 0;
}

static int git_path_list(int id, int argc, char **argv, bool json, struct output *out) {
    const char *ref = argc ? argv[0] : "HEAD";
    struct git_bytes data;
    char suffix[PATH_MAX], filter[64], oid[65];
    const char *changed[12] = {"git", "diff", "--name-only", "-z", "--no-ext-diff", "--no-textconv"};
    const char *tree[] = {"git", "ls-tree", "-rz", "--name-only", ref, NULL};
    const char *show[] = {"git", "show", "-z", "--no-notes", "--no-show-signature", "--format=",
                          "--name-only", oid, "--", NULL};
    const char *untracked[] = {"git", "ls-files", "-z", "--others", "--exclude-standard", NULL};
    const char *trees[] = {"git", "worktree", "list", "--porcelain", "-z", NULL};
    const char *const *cmd;
    if (id == 32) {
        if (git_changed_args(argc, argv, changed, filter, sizeof(filter))) return DEFER;
        cmd = changed;
    } else if (id == 39 || id == 40) {
        if (argc > 1 || !git_argument(ref)) return DEFER;
        cmd = tree;
        if (id == 40) {
            if (strlen(ref) + sizeof("^{commit}") > sizeof(suffix)) return DEFER;
            snprintf(suffix, sizeof(suffix), "%s^{commit}", ref);
            const char *resolve[] = {"git", "rev-parse", "--verify", "--end-of-options", suffix, NULL};
            int rc = git_collect(resolve, &data, true);
            if (rc) return rc;
            size_t digits = strspn(data.bytes, "0123456789abcdef");
            if ((digits != 40 && digits != 64) || data.len != digits + 1 || data.bytes[digits] != '\n')
                return DEFER;
            memcpy(oid, data.bytes, digits);
            oid[digits] = 0;
            cmd = show;
        }
    } else {
        if (argc) return DEFER;
        cmd = id == 43 ? untracked : trees;
    }
    int rc = git_collect(cmd, &data, true);
    return rc ? rc : git_paths_output(&data, id, json, out);
}

static int git_divergence(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (argc != 2 || !git_argument(argv[0]) || !git_argument(argv[1])) return DEFER;
    char span[2 * PATH_MAX];
    int used = snprintf(span, sizeof(span), "%s...%s", argv[0], argv[1]);
    if (used < 0 || (size_t)used >= sizeof(span)) return DEFER;
    const char *cmd[] = {"git", "rev-list", "--left-right", "--count", "--end-of-options", span, "--", NULL};
    struct git_bytes data;
    int rc = git_collect(cmd, &data, true);
    if (rc) return rc;
    char *left = data.bytes, *right = strchr(left, '\t');
    if (!right || !data.len || data.bytes[data.len - 1] != '\n') return DEFER;
    *right++ = 0;
    data.bytes[data.len - 1] = 0;
    if (!*left || !*right || strspn(left, "0123456789") != strlen(left) ||
        strspn(right, "0123456789") != strlen(right)) return DEFER;
    append(out, json ? "{\"left\":%s,\"right\":%s}\n" : "%s\t%s\n", left, right);
    return 0;
}

static int git_branch_refs(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    (void)argv;
    if (argc) return DEFER;
    const char *cmd[] = {"git", "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads", NULL};
    struct git_bytes data;
    int rc = git_collect(cmd, &data, true);
    if (rc) return rc;
    if (data.len != strlen(data.bytes) || !valid_utf8(data.bytes)) return DEFER;
    if (!json) {
        append(out, "%s", data.bytes);
        return 0;
    }
    append(out, "{\"branches\":[");
    for (char *p = data.bytes; *p && !out->overflow;) {
        char *lf = strchr(p, '\n');
        if (!lf) return DEFER;
        *lf = 0;
        char *sha = strrchr(p, ' ');
        if (!sha) return DEFER;
        *sha++ = 0;
        if (p != data.bytes) append(out, ",");
        append(out, "{\"name\":");
        write_json_string(out, p);
        append(out, ",\"sha\":");
        write_json_string(out, sha);
        append(out, "}");
        p = lf + 1;
    }
    append(out, "]}\n");
    return 0;
}

static int git_tracked_count(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    (void)argv;
    if (argc) return DEFER;
    const char *cmd[] = {"git", "ls-files", "-z", NULL};
    struct capture c;
    int rc = capture_argv(cmd, NULL, true, -1, &c);
    if (rc) return rc;
    struct stat st;
    uint64_t total = 0;
    if (c.status || fstat(c.err_fd, &st) || st.st_size) rc = DEFER;
    char chunk[32768];
    while (!rc) {
        ssize_t n = read(c.out_fd, chunk, sizeof(chunk));
        if (n < 0) rc = DEFER;
        if (n <= 0) break;
        for (ssize_t i = 0; i < n; ++i)
            if (!chunk[i]) ++total;
    }
    capture_close(&c);
    if (!rc) append(out, json ? "{\"count\":%" PRIu64 "}\n" : "%" PRIu64 "\n", total);
    return rc;
}

static int git_contains(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (argc < 1 || argc > 2 || !git_argument(argv[0]) || (argc == 2 && !git_argument(argv[1])))
        return DEFER;
    const char *cmd[] = {"git", "merge-base", "--is-ancestor", "--", argv[0], argc == 2 ? argv[1] : "HEAD", NULL};
    struct capture c;
    int rc = capture_argv(cmd, NULL, true, 30000, &c);
    if (rc) return rc == 124 ? capture_timeout(cmd, 30) : rc;
    rc = c.status;
    capture_close(&c);
    if (rc != 0 && rc != 1) return DEFER;
    if (json) append(out, "{\"contains\":%s}\n", rc ? "false" : "true");
    return rc;
}
