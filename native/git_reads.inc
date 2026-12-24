#include <sys/mman.h>

/* Local Git projections. Keep byte delimiters until the output field is known. */
enum { GIT_READ_LIMIT = 65536 };

struct git_bytes {
    size_t len;
    char bytes[GIT_READ_LIMIT + 1];
};

static int git_collect(const char *const cmd[], struct git_bytes *data) {
    struct capture c;
    int rc = capture_argv(cmd, NULL, true, 30000, &c);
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

/* Forward exact committed bytes, including CR, NUL and an unterminated
 * final line. Block counting also handles very late ranges. */
static int git_raw_slice(struct capture_reader *reader, struct range range, bool *complete) {
    char buf[65536];
    uint64_t skip = (uint64_t)(range.first - 1), keep = (uint64_t)(range.last - range.first) + 1;
    while (keep) {
        ssize_t n = capture_read(reader, buf, sizeof(buf));
        if (n < 0) return errno;
        if (!n) break;
        uint64_t lines;
        size_t start = line_span(buf, (size_t)n, skip, &lines);
        skip -= lines;
        size_t end = start + line_span(buf + start, (size_t)n - start, keep, &lines);
        keep -= lines;
        while (start < end) {
            ssize_t written = write(STDOUT_FILENO, buf + start, end - start);
            if (written < 0 && errno == EINTR) continue;
            if (written <= 0) return written < 0 ? errno : EIO;
            start += (size_t)written;
        }
    }
    *complete = !keep;
    return 0;
}

/* Read the requested range from one cat-file process. A short read can
 * close the pipe before Git finishes writing the rest of a large object. */
static int git_stream(const char *blob, struct range range, bool raw, bool numbered, struct output *out) {
    int ends[2];
    if (!capture_pipe(ends)) return DEFER;
    const char *cmd[] = {"git", "cat-file", "blob", blob, NULL};
    int null = capture_fd(open("/dev/null", O_RDWR | O_CLOEXEC));
    pid_t child = null < 0 ? -1 : capture_launch(cmd, NULL, true, null, ends[1], raw ? -1 : null, NULL);
    if (null >= 0) close(null);
    close(ends[1]);
    if (child < 0) {
        close(ends[0]);
        return DEFER;
    }
    struct capture_reader reader = {.fd = ends[0], .deadline = clock_ms() + 30000};
    struct render_file rendered = {.fd = -1};
    bool complete = false, ok = false;
    int error = 0;
    if (raw) {
        signal(SIGPIPE, SIG_IGN);
        error = git_raw_slice(&reader, range, &complete);
    } else {
        FILE *stream = fopencookie(&reader, "r", (cookie_io_functions_t){.read = capture_read});
        if (stream) {
            ok = read_range(stream, range, numbered ? range.first : 0, out, &rendered, &complete, NULL);
            fclose(stream);
        }
    }
    int status;
    bool reaped = capture_reap(&reader, child, &status);
    if (reader.expired) {
        finish_range(&rendered, out, false);
        return capture_timeout(cmd, 30);
    }
    bool success = reaped && ((WIFEXITED(status) && WEXITSTATUS(status) == 0) ||
                   ((complete || error == EPIPE) && WIFSIGNALED(status) && WTERMSIG(status) == SIGPIPE));
    if (!raw) return finish_range(&rendered, out, ok && success) ? 0 : DEFER;
    /* Raw output may already be visible, so it must never be replayed. */
    if (error && error != EPIPE) {
        fprintf(stderr, "cops: raw Git lines: %s\n", strerror(error));
        return 2;
    }
    return success ? 0 : 2;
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
    long first = 1, last = LONG_MAX;
    if (!count || !strchr(words[0], ':') || (count >= 2 && !positive(words[1], &first)) ||
        (count == 3 && (!positive(words[2], &last) || first > last)))
        return DEFER;
    if (count == 2) last = first;
    if (raw && (numbered || json)) return DEFER;
    out->capacity = 8192;
    out->json = json;
    if (json) {
        append(out, "{\"blob\":");
        write_json_string(out, words[0]);
        append(out, ",\"first\":%ld,\"lines\":[", first);
    }
    int rc = git_stream(words[0], (struct range){first, last}, raw, numbered, out);
    if (rc == 124) {
        release_output(out);
        *out = (struct output){0};
    } else if (json) append(out, "]}\n");
    return rc;
}

struct tree_options;
static int git_listing(const char *const cmd[], int id, const struct tree_options *opts, bool json, struct output *out);

static int git_commits(int id, int argc, char **argv, bool json, struct output *out) {
    bool last = id == 31, full = false, have_word = false;
    const char *ref = "HEAD";
    long limit = 5;
    for (int i = 0; i < argc; ++i) {
        if (!strcmp(argv[i], "--full") || (!last && !strcmp(argv[i], "-f"))) {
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
        "--no-decorate", "--no-color", full ? "--format=%H%x00%s" : "--format=%h%x00%s",
        "--end-of-options", ref, "--", NULL};
    return git_listing(last ? cmd_last : cmd_history, id, NULL, json, out);
}

static int write_commits(char *data, size_t len, bool last, bool json, struct output *out) {
    if (last && !len) return DEFER;
    if (json && !last) append(out, "{\"commits\":[");
    char *p = data, *stop = p + len;
    while (p < stop && !out->overflow) {
        char *sep = memchr(p, 0, (size_t)(stop - p));
        if (!sep) return DEFER;
        char *subject = sep + 1;
        char *lf = memchr(subject, '\n', (size_t)(stop - subject));
        if (!lf || memchr(subject, 0, (size_t)(lf - subject))) return DEFER;
        *lf = 0;
        if (!valid_utf8(p) || !valid_utf8(subject)) return DEFER;
        if (json) {
            if (p != data) append(out, ",");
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
    int n = 8;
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

#include "git_tree.inc"

static bool git_display_path(struct output *out, const char *path) {
    if (!valid_utf8(path)) return false;
    if (py_printable(path))
        append(out, "%s", path);
    else
        write_json_string(out, path);
    return true;
}

static int git_paths_output(char *p, size_t len, int id, bool json, struct output *out) {
    char *stop = p + len;
    bool first = true;
    if (len && stop[-1] != 0) return DEFER;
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
    struct tree_options opts = {.limit = 40};
    struct git_bytes data;
    char suffix[PATH_MAX], filter[64], oid[65];
    const char *changed[14] = {"git", "-c", "diff.autoRefreshIndex=false", "diff",
                               "--name-only", "-z", "--no-ext-diff", "--no-textconv"};
    const char *tree[] = {"git", "ls-tree", "-rz", "--name-only", ref, NULL};
    const char *show[] = {"git", "show", "-z", "--no-notes", "--no-show-signature", "--format=",
                          "--name-only", oid, "--", NULL};
    const char *untracked[] = {"git", "ls-files", "-z", "--others", "--exclude-standard", NULL};
    const char *trees[] = {"git", "worktree", "list", "--porcelain", "-z", NULL};
    const char *const *cmd;
    if (id == 32) {
        if (git_changed_args(argc, argv, changed, filter, sizeof(filter))) return DEFER;
        cmd = changed;
    } else if (id == 13) {
        ref = NULL;
        for (int i = 0; i < argc; ++i) {
            int option = tree_option(&opts, argc, argv, &i);
            if (option < 0) return DEFER;
            if (option) continue;
            if (*argv[i] == '-' || !valid_utf8(argv[i])) return DEFER;
            if (!ref) ref = argv[i];
            else if (!opts.match) opts.match = argv[i];
            else return DEFER;
        }
        if (ref && !git_argument(ref)) return DEFER;
        tree[4] = ref ? ref : "HEAD";
        cmd = tree;
    } else if (id == 39 || id == 40) {
        if (argc > 1 || !git_argument(ref)) return DEFER;
        cmd = tree;
        if (id == 40) {
            if (strlen(ref) + sizeof("^{commit}") > sizeof(suffix)) return DEFER;
            snprintf(suffix, sizeof(suffix), "%s^{commit}", ref);
            /* Git can peel a plain revision itself. Resolve anything else
             * first so a range or exclusion never reaches git show. */
            if (git_single_object(ref) && !strchr(ref, ':')) {
                show[COUNT(show) - 3] = suffix;
                return git_listing(show, id, &opts, json, out);
            }
            const char *resolve[] = {"git", "rev-parse", "--verify", "--end-of-options", suffix, NULL};
            int rc = git_collect(resolve, &data);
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
    return git_listing(cmd, id, &opts, json, out);
}

static int git_divergence(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (argc != 2 || !git_argument(argv[0]) || !git_argument(argv[1])) return DEFER;
    char span[2 * PATH_MAX];
    int used = snprintf(span, sizeof(span), "%s...%s", argv[0], argv[1]);
    if (used < 0 || (size_t)used >= sizeof(span)) return DEFER;
    const char *cmd[] = {"git", "rev-list", "--left-right", "--count", "--end-of-options", span, "--", NULL};
    struct git_bytes data;
    int rc = git_collect(cmd, &data);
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
    (void)argv;
    if (argc) return DEFER;
    const char *cmd[] = {"git", "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads", NULL};
    return git_listing(cmd, id, NULL, json, out);
}

static int write_branches(char *data, size_t len, bool json, struct output *out) {
    if (memchr(data, 0, len)) return DEFER;
    if (json) append(out, "{\"branches\":[");
    for (char *p = data; p < data + len && !out->overflow;) {
        char *lf = memchr(p, '\n', (size_t)(data + len - p));
        if (!lf) return DEFER;
        *lf = 0;
        if (!valid_utf8(p)) return DEFER;
        if (!json) {
            append(out, "%s\n", p);
            p = lf + 1;
            continue;
        }
        char *sha = strrchr(p, ' ');
        if (!sha) return DEFER;
        *sha++ = 0;
        if (p != data) append(out, ",");
        append(out, "{\"name\":");
        write_json_string(out, p);
        append(out, ",\"sha\":");
        write_json_string(out, sha);
        append(out, "}");
        p = lf + 1;
    }
    if (json) append(out, "]}\n");
    return 0;
}

/* Git has already produced a complete, seekable capture. Use it in place
 * even when path names or log entries exceed the scalar scratch buffer. */
static int git_listing(const char *const cmd[], int id, const struct tree_options *opts, bool json, struct output *out) {
    struct capture c;
    int rc = capture_argv(cmd, NULL, true, 30000, &c);
    if (rc) return rc == 124 ? capture_timeout(cmd, 30) : rc;
    struct stat st;
    rc = DEFER;
    if (!c.status && !fstat(c.out_fd, &st) && st.st_size >= 0 && st.st_size <= 32 * 1024 * 1024) {
        size_t len = (size_t)st.st_size;
        char empty = 0;
        char *data = len ? mmap(NULL, len, PROT_READ | PROT_WRITE, MAP_PRIVATE, c.out_fd, 0) : &empty;
        if (data != MAP_FAILED) {
            out->capacity = 8192;
            out->json = json;
            if (id == 13) rc = tree_page(data, len, opts, false, out);
            else if (id == 31 || id == 42) rc = write_commits(data, len, id == 31, json, out);
            else if (id == 44) rc = write_branches(data, len, json, out);
            else rc = git_paths_output(data, len, id, json, out);
            if (len) munmap(data, len);
        }
    }
    capture_close(&c);
    return rc;
}

static int git_tracked_count(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    (void)argv;
    if (argc) return DEFER;
    const char *cmd[] = {"git", "ls-files", "-z", NULL};
    return count_paths(cmd, true, json, out);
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
