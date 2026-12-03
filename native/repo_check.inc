/* Repository commands use one operation deadline, including any compatibility handoff. */
struct repo_options {
    const char *path, *range;
    long limit;
    bool staged;
};

static bool repo_options(int id, int argc, char **argv, struct repo_options *opts) {
    *opts = (struct repo_options){.limit = id == 49 ? 20 : 12, .staged = id == 153};
    double seconds = 30;
    for (int i = 0; i < argc; ++i) {
        const char *a = argv[i];
        if (id != 49 && !strcmp(a, "--staged")) {
            opts->staged = true;
        } else if (id != 49 && !strcmp(a, "--range")) {
            if (++i == argc || !git_argument(argv[i])) return false;
            opts->range = argv[i];
        } else if (!strcmp(a, "--limit")) {
            if (++i == argc || !positive(argv[i], &opts->limit)) return false;
        } else if (!strcmp(a, "--timeout")) {
            if (++i == argc || strspn(argv[i], "+-.0123456789eE") != strlen(argv[i])) return false;
            char *end;
            seconds = strtod(argv[i], &end);
            if (*end || !(seconds >= .001 && seconds <= 31536000)) return false;
        } else if (opts->path || *a == '-' || *a == '~' || !valid_utf8(a)) {
            return false;
        } else {
            opts->path = *a ? a : ".";
        }
    }
    if (opts->staged && opts->range) return false;
    if (!opts->path) opts->path = ".";
    repo_deadline_ms = clock_ms() + (int64_t)(seconds * 1000);
    return true;
}

static int repo_git(const char *const cmd[], struct git_bytes *data, bool check, int *status) {
    int64_t left = repo_deadline_ms - clock_ms();
    if (left <= 0) return capture_timeout(cmd, 0);
    int ms = left < 30000 ? (int)left : 30000;
    struct capture c;
    int rc = capture_argv(cmd, NULL, true, ms, &c);
    if (rc) return rc == 124 ? capture_timeout(cmd, ms * .001) : rc;
    *status = c.status;
    struct stat st;
    rc = DEFER;
    if ((!c.status || (check && c.status == 2)) && !fstat(c.out_fd, &st) &&
        st.st_size >= 0 && st.st_size <= GIT_READ_LIMIT &&
        pread(c.out_fd, data->bytes, (size_t)st.st_size, 0) == st.st_size) {
        data->len = (size_t)st.st_size;
        data->bytes[data->len] = 0;
        rc = 0;
    }
    capture_close(&c);
    return rc;
}

static int repo_line(const char *const cmd[], char *dest, size_t capacity) {
    struct git_bytes data;
    int status;
    int rc = repo_git(cmd, &data, false, &status);
    if (rc) return rc;
    if (!data.len || data.bytes[data.len - 1] != '\n' || data.len > capacity ||
        strlen(data.bytes) != data.len || !valid_utf8(data.bytes)) return DEFER;
    memcpy(dest, data.bytes, data.len - 1);
    dest[data.len - 1] = 0;
    return 0;
}

struct repo_range {
    char base[65], head[65], spec[2 * 65 + 3];
};

static int repo_resolve(const char *root, const char *range, struct repo_range *refs) {
    const char *sep = strstr(range, "..");
    if (!sep || sep == range || strchr(range, '\n')) return DEFER;
    int dots = sep[2] == '.' ? 3 : 2;
    if (!sep[dots] || sep[dots] == '.') return DEFER;
    char base[PATH_MAX], head[PATH_MAX];
    if ((size_t)(sep - range) + sizeof("^{commit}") > sizeof(base) ||
        strlen(sep + dots) + sizeof("^{commit}") > sizeof(head)) return DEFER;
    snprintf(base, sizeof(base), "%.*s^{commit}", (int)(sep - range), range);
    snprintf(head, sizeof(head), "%s^{commit}", sep + dots);
    const char *cmd[] = {"git", "-C", root, "rev-parse", "--verify", "--end-of-options", base, NULL};
    for (int i = 0; i < 2; ++i) {
        char *oid = i == 0 ? refs->base : refs->head;
        if (i) cmd[6] = head;
        int rc = repo_line(cmd, oid, sizeof(refs->base));
        if (rc) return rc;
        size_t digits = strspn(oid, "0123456789abcdef");
        if ((digits != 40 && digits != 64) || oid[digits]) return DEFER;
    }
    snprintf(refs->spec, sizeof(refs->spec), "%s%.*s%s", refs->base, dots, sep, refs->head);
    return 0;
}

struct repo_stats {
    size_t count;
    uint64_t added, deleted;
};

static bool repo_add_count(char *word, uint64_t *total) {
    if (!strcmp(word, "-")) return true;
    if (!*word || strspn(word, "0123456789") != strlen(word) || (*word == '0' && word[1])) return false;
    errno = 0;
    uint64_t count = strtoull(word, NULL, 10);
    if (errno || UINT64_MAX - *total < count) return false;
    *total += count;
    return true;
}

static char *repo_record(char **start, const char *end) {
    if (*start >= end) return NULL;
    char *value = *start;
    *start += strlen(value) + 1;
    return value;
}

static bool repo_files(struct git_bytes *data, long limit, bool json,
                       struct repo_stats *stats, struct output *out) {
    char *p = data->bytes, *end = p + data->len;
    if (data->len && end[-1] != 0) return false;
    while (p < end) {
        char *added = repo_record(&p, end), *deleted = strchr(added, '\t');
        if (!deleted) return false;
        *deleted++ = 0;
        char *path = strchr(deleted, '\t'), *old = NULL;
        if (!path) return false;
        *path++ = 0;
        if (!repo_add_count(added, &stats->added) || !repo_add_count(deleted, &stats->deleted)) return false;
        if (!*path) {
            old = repo_record(&p, end);
            path = repo_record(&p, end);
            if (!old || !path) return false;
        }
        if (++stats->count > (size_t)limit) continue;
        if (!valid_utf8(path) || (old && !valid_utf8(old))) return false;
        if (json) {
            append(out, "%s{\"added\":%s,\"deleted\":%s,", stats->count == 1 ? "" : ",",
                   *added == '-' ? "null" : added, *deleted == '-' ? "null" : deleted);
            if (old) {
                append(out, "\"old_path\":");
                write_json_string(out, old);
                append(out, ",");
            }
            append(out, "\"path\":");
        } else {
            append(out, "  ");
        }
        write_json_string(out, path);
        append(out, json ? "}" : "\n");
    }
    return !out->overflow;
}

static bool repo_separator(unsigned cp) {
    return (cp >= 10 && cp <= 13) || (cp >= 28 && cp <= 30) || cp == 0x85 ||
           cp == 0x2028 || cp == 0x2029;
}

static bool repo_diagnostic(struct git_bytes *data, long limit, struct output *preview, bool *truncated) {
    if (strlen(data->bytes) != data->len || !valid_utf8(data->bytes)) return false;
    const unsigned char *p = (const unsigned char *)data->bytes;
    int chars = 0;
    for (long line = 0; *p && line < limit && chars < 2000; ++line) {
        if (line) {
            append(preview, "\n");
            ++chars;
        }
        while (*p && chars < 2000) {
            const unsigned char *start = p;
            unsigned cp = path_point(&p);
            if (repo_separator(cp)) {
                if (cp == '\r' && *p == '\n') ++p;
                break;
            }
            append(preview, "%.*s", (int)(p - start), (const char *)start);
            ++chars;
        }
    }
    size_t len = data->len;
    if (len && data->bytes[len - 1] == '\n') --len;
    *truncated = preview->size != len || memcmp(preview->bytes, data->bytes, len);
    return !preview->overflow;
}

static int repo_diff(const char *root, const char *name, const char *spec, long limit,
                     bool json, struct output *out, bool *passed) {
    const char *cmd[] = {"git", "-C", root, "diff", "--no-color", "--no-ext-diff", "--no-textconv",
                         "--no-relative", "--numstat", "-z", spec, "--", NULL};
    if (!spec) {
        cmd[10] = "--";
        cmd[11] = NULL;
    }
    struct git_bytes data;
    int status;
    int rc = repo_git(cmd, &data, false, &status);
    if (rc) return rc;
    struct repo_stats stats = {0};
    struct output files = {0}, preview = {0};
    if (!repo_files(&data, limit, json, &stats, &files)) return DEFER;
    cmd[8] = "--check";
    cmd[9] = spec ? spec : "--";
    cmd[10] = spec ? "--" : NULL;
    cmd[11] = NULL;
    rc = repo_git(cmd, &data, true, &status);
    if (rc) return rc;
    bool truncated;
    if ((status && !data.len) || !repo_diagnostic(&data, limit, &preview, &truncated)) return DEFER;
    bool ok = status == 0;
    *passed &= ok;
    if (json) {
        append(out, "{\"scope\":");
        write_json_string(out, name);
        append(out, ",\"passed\":%s,\"files_total\":%zu,\"added\":%" PRIu64 ",\"deleted\":%" PRIu64
                    ",\"files\":[%s],\"diagnostics\":", ok ? "true" : "false",
               stats.count, stats.added, stats.deleted, files.bytes);
        write_json_string(out, preview.bytes);
        append(out, ",\"diagnostics_truncated\":%s}", truncated ? "true" : "false");
    } else {
        append(out, "%s  %s  %zu files  +%" PRIu64 " -%" PRIu64 "\n%s", ok ? "PASS" : "FAIL",
               name, stats.count, stats.added, stats.deleted, files.bytes);
        if (stats.count > (size_t)limit) append(out, "  … %zu more files\n", stats.count - (size_t)limit);
        if (preview.size) {
            append(out, "%s\n", preview.bytes);
            if (truncated) append(out, "  … additional diagnostics available with --save\n");
        }
    }
    return out->overflow ? DEFER : 0;
}

static int repo_check(int id, int argc, char **argv, bool json, struct output *out) {
    struct repo_options opts;
    if (!repo_options(id, argc, argv, &opts)) return DEFER;
    char root[PATH_MAX];
    const char *cmd[] = {"git", "-C", opts.path, "rev-parse", "--show-toplevel", NULL};
    int rc = repo_line(cmd, root, sizeof(root));
    if (rc) return rc;
    struct repo_range refs = {0};
    if (opts.range) {
        rc = repo_resolve(root, opts.range, &refs);
        if (rc) return rc;
    }
    struct output groups = {0};
    bool passed = true;
    rc = repo_diff(root, opts.range ? opts.range : "staged", opts.range ? refs.spec : "--cached",
                   opts.limit, json, &groups, &passed);
    if (rc) return rc;
    if (!opts.staged && !opts.range) {
        if (json) append(&groups, ",");
        rc = repo_diff(root, "unstaged", NULL, opts.limit, json, &groups, &passed);
        if (rc) return rc;
    }
    if (json) {
        append(out, "{\"root\":");
        write_json_string(out, root);
        append(out, ",\"passed\":%s,\"revisions\":{", passed ? "true" : "false");
        if (opts.range) append(out, "\"base\":\"%s\",\"head\":\"%s\"", refs.base, refs.head);
        append(out, "},\"diffs\":[%s]}\n", groups.bytes);
    } else {
        append(out, "%s", groups.bytes);
    }
    return passed ? 0 : 1;
}

#ifdef COPS_JANSSON
static bool repo_status(struct git_bytes *data, long limit, json_t *branch, json_t *changes, int *count) {
    char *p = data->bytes, *end = p + data->len;
    if (data->len && end[-1] != 0) return false;
    while (p < end) {
        char *row = repo_record(&p, end);
        if (!strncmp(row, "# branch.", 9)) {
            char *key = row + 9, *value = strchr(key, ' ');
            if (!value) return false;
            *value++ = 0;
            if (json_object_set_new(branch, key, json_string(value))) return false;
            continue;
        }
        if (!row[0] || row[1] != ' ') continue;
        char code[3] = "??", *path = row + 2, *old = NULL;
        if (row[0] != '?') {
            int fields = row[0] == '1' ? 8 : row[0] == '2' ? 9 : row[0] == 'u' ? 10 : 0;
            if (!fields) continue;
            if (strlen(path) < 3 || path[2] != ' ') return false;
            memcpy(code, path, 2);
            for (int i = 1; i < fields; ++i) {
                path = strchr(path, ' ');
                if (!path) return false;
                ++path;
            }
            if (row[0] == '2' && !(old = repo_record(&p, end))) return false;
        }
        if (++*count > limit) continue;
        json_auto_t *entry = json_pack("{s:s,s:s}", "status", code, "path", path);
        if (!entry || (old && json_object_set_new(entry, "original_path", json_string(old))) ||
            json_array_append(changes, entry)) return false;
    }
    return true;
}

static bool repo_worktrees(struct git_bytes *data, long limit, json_t *trees, int *count) {
    char *p = data->bytes, *end = p + data->len;
    if (data->len && end[-1] != 0) return false;
    while (p < end) {
        json_auto_t *entry = json_object();
        if (!entry) return false;
        while (p < end) {
            char *key = repo_record(&p, end);
            if (!*key) break;
            char *value = strchr(key, ' ');
            if (value) *value++ = 0;
            if (json_object_set_new(entry, key, value && *value ? json_string(value) : json_true()))
                return false;
        }
        if (json_object_get(entry, "worktree") && ++*count <= limit && json_array_append(trees, entry))
            return false;
    }
    return true;
}

static bool repo_instruction_dir(const char *dir, size_t len, json_t *files) {
    const char *names[] = {"AGENTS.override.md", "AGENTS.md"};
    for (size_t i = 0; i < COUNT(names); ++i) {
        char file[PATH_MAX];
        int n = snprintf(file, sizeof(file), "%.*s%s%s", (int)len, dir,
                         len && dir[len - 1] == '/' ? "" : "/", names[i]);
        if (n < 0 || (size_t)n >= sizeof(file)) return false;
        struct stat st;
        if (stat(file, &st) || !S_ISREG(st.st_mode)) continue;
        for (size_t j = 0; j < json_array_size(files); ++j)
            if (!strcmp(json_string_value(json_array_get(files, j)), file)) return true;
        return json_array_append_new(files, json_string(file)) == 0;
    }
    return true;
}

static bool repo_instructions(const char *path, json_t *files) {
    const char *home = getenv("CODEX_HOME");
    char def[PATH_MAX];
    if (!home) {
        home = getenv("HOME");
        if (!home) return false;
        int n = snprintf(def, sizeof(def), "%s/.codex", home);
        if (n < 0 || (size_t)n >= sizeof(def)) return false;
        home = def;
    }
    /* Let pathlib expand and normalize noncanonical or relative configuration homes. */
    if (*home != '/' || !simple_path(home) || !repo_instruction_dir(home, strlen(home), files)) return false;
    if (!repo_instruction_dir("/", 1, files)) return false;
    const char *p = path + 1;
    while (*p) {
        p += strcspn(p, "/");
        if (!repo_instruction_dir(path, (size_t)(p - path), files)) return false;
        if (*p) ++p;
    }
    return true;
}

static int repo_inspect(int id, int argc, char **argv, bool json, struct output *out) {
    struct repo_options opts;
    if (!repo_options(id, argc, argv, &opts)) return DEFER;
    char path[PATH_MAX], root[PATH_MAX];
    if (!realpath(opts.path, path) || !valid_utf8(path)) return DEFER;
    struct stat st;
    if (stat(path, &st)) return DEFER;
    if (S_ISREG(st.st_mode)) {
        char *slash = strrchr(path, '/');
        if (!slash) return DEFER;
        if (slash == path) ++slash;
        *slash = 0;
    }
    const char *cmd[] = {"git", "-C", path, "rev-parse", "--show-toplevel", NULL};
    int rc = repo_line(cmd, root, sizeof(root));
    if (rc) return rc;
    struct git_bytes data;
    int status, nchanges = 0, ntrees = 0;
    json_auto_t *branch = json_object(), *changes = json_array(), *trees = json_array(), *files = json_array();
    if (!branch || !changes || !trees || !files) return DEFER;
    const char *status_cmd[] = {"git", "-C", root, "status", "--porcelain=v2", "--branch", "-z",
                                "--untracked-files=normal", NULL};
    rc = repo_git(status_cmd, &data, false, &status);
    if (rc) return rc;
    if (!repo_status(&data, opts.limit, branch, changes, &nchanges)) return DEFER;
    const char *tree_cmd[] = {"git", "-C", root, "worktree", "list", "--porcelain", "-z", NULL};
    rc = repo_git(tree_cmd, &data, false, &status);
    if (rc) return rc;
    if (!repo_worktrees(&data, opts.limit, trees, &ntrees) || !repo_instructions(path, files)) return DEFER;
    if (json) {
        json_auto_t *result = json_pack("{s:s,s:O,s:b,s:i,s:O,s:i,s:O,s:O}", "root", root,
            "branch", branch, "clean", nchanges == 0, "changes_total", nchanges, "changes", changes,
            "worktrees_total", ntrees, "worktrees", trees, "instruction_files", files);
        if (!result || !render_value(out, result, true, 0)) return DEFER;
        append(out, "\n");
    } else {
        struct output pretty = {0};
        if (!render_value(&pretty, branch, false, 0)) return DEFER;
        append(out, "Repository: %s\nBranch: ", root);
        job_ascii_json(out, pretty.bytes);
        append(out, "\nChanges: %d; worktrees: %d\n", nchanges, ntrees);
        size_t i;
        json_t *row;
        json_array_foreach(changes, i, row) {
            append(out, "  %s ", json_string_value(json_object_get(row, "status")));
            write_json_string(out, json_string_value(json_object_get(row, "path")));
            append(out, "\n");
        }
        if (nchanges > opts.limit) append(out, "  … %ld more; use --limit or --save\n", nchanges - opts.limit);
        json_array_foreach(trees, i, row) {
            const char *wt = json_string_value(json_object_get(row, "worktree"));
            const char *head = json_string_value(json_object_get(row, "branch"));
            if (!wt) return DEFER;
            append(out, "Worktree: %s (%s)\n", wt, head ? head : "detached");
        }
        if (ntrees > opts.limit) append(out, "  … %ld more worktrees; use --limit or --save\n", ntrees - opts.limit);
        json_array_foreach(files, i, row) append(out, "Instructions: %s\n", json_string_value(row));
    }
    return 0;
}
#endif
