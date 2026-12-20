#include <sys/mman.h>

/* Repository commands use one operation deadline, including any compatibility handoff. */
struct repo_options {
    const char *path, *range;
    const char *pathspecs[64];
    size_t npaths;
    long limit, log, context;
    bool staged, full, quiet, brief, short_status, check_new, patch_page, locations;
};

static bool repo_options(int id, int argc, char **argv, struct repo_options *opts) {
    *opts = (struct repo_options){.limit = id == 49 || id == 51 ? 20 : 12, .staged = id == 153, .context = -1};
    double seconds = 30;
    for (int i = 0; i < argc; ++i) {
        const char *a = argv[i];
        if (id == 51 && (!strcmp(a, "--full") || !strcmp(a, "-f"))) {
            opts->full = true;
        } else if (id == 51 && (!strcmp(a, "--short") || !strcmp(a, "-s"))) {
            opts->short_status = true;
        } else if (id == 51 && (!strcmp(a, "-u") || !strcmp(a, "--untracked"))) {
            opts->check_new = true;
        } else if (id == 51 && (!strcmp(a, "-su") || !strcmp(a, "-us"))) {
            opts->check_new = opts->short_status = true;
        } else if (id == 51 && (!strcmp(a, "--quiet") || !strcmp(a, "-q"))) {
            opts->quiet = true;
        } else if ((id == 50 || id == 153) && (!strcmp(a, "-q") || !strcmp(a, "--brief"))) {
            opts->brief = true;
        } else if (id != 49 && !strcmp(a, "--staged")) {
            opts->staged = true;
        } else if (id != 49 && !strcmp(a, "--range")) {
            if (++i == argc || !git_argument(argv[i])) return false;
            opts->range = argv[i];
        } else if (id != 49 && (!strcmp(a, "-g") || !strcmp(a, "--pathspec"))) {
            if (++i == argc || !git_argument(argv[i]) || opts->npaths == COUNT(opts->pathspecs)) return false;
            opts->pathspecs[opts->npaths++] = argv[i];
        } else if (!strcmp(a, "--limit") || (id == 51 && !strcmp(a, "-n"))) {
            if (++i == argc || !positive(argv[i], &opts->limit)) return false;
        } else if (id == 51 && (!strcmp(a, "--log") || !strcmp(a, "-l"))) {
            if (++i == argc || !positive(argv[i], &opts->log)) return false;
        } else if (id == 51 && a[0] == '-' && (a[1] == 'l' || a[1] == 'n')) {
            if (!positive(a + 2, a[1] == 'l' ? &opts->log : &opts->limit)) return false;
        } else if (id == 51 && (!strcmp(a, "-L") || !strcmp(a, "--locations"))) {
            opts->locations = true;
        } else if (id == 51 && (!strcmp(a, "-p") || !strcmp(a, "--patch"))) {
            if (opts->context < 0) opts->context = 2;
        } else if (id == 51 && (!strncmp(a, "-U", 2) || !strcmp(a, "--unified"))) {
            const char *num = a + 2;
            if (!*num || a[1] == '-') {
                if (++i == argc) return false;
                num = argv[i];
            }
            if (!strcmp(num, "0")) opts->context = 0;
            else if (!positive(num, &opts->context)) return false;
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
    if (opts->short_status && (opts->staged || opts->range || opts->full ||
                               opts->context >= 0 || opts->locations)) return false;
    if (opts->locations) {
        if (opts->context >= 0) return false;
        opts->context = 0;
    }
    if (!opts->path) opts->path = ".";
    repo_deadline_ms = clock_ms() + (int64_t)(seconds * 1000);
    return true;
}

/* Keep small answers inline. Parse large, private Git captures in place,
 * including the patch that can follow a NUL-delimited --numstat table. */
struct repo_data {
    char *bytes;
    size_t len, offset;
    int status;
    bool reject_stderr, no_index;
    char small[4096];
};

static void repo_clear(struct repo_data *data) {
    if (data->bytes && data->bytes != data->small) munmap(data->bytes, data->len + 1);
    data->bytes = data->small;
    data->len = data->offset = 0;
}

#define REPO_DATA(name) struct repo_data name __attribute__((cleanup(repo_clear))) = {0}

static int repo_git(const char *const cmd[], struct repo_data *data, bool check) {
    repo_clear(data);
    int64_t left = repo_deadline_ms - clock_ms();
    if (left <= 0) return capture_timeout(cmd, 0);
    int ms = left < 30000 ? (int)left : 30000;
    struct capture c;
    int rc = capture_argv(cmd, NULL, true, ms, &c);
    if (rc) return rc == 124 ? capture_timeout(cmd, ms * .001) : rc;
    data->status = c.status;
    struct stat st;
    rc = DEFER;
    /* A clean --no-index comparison against /dev/null exits 1 for a new file. */
    if ((c.status == (data->no_index ? 1 : 0) || (check && c.status == 2)) &&
        (!data->reject_stderr || (!fstat(c.err_fd, &st) && !st.st_size)) && !fstat(c.out_fd, &st) &&
        st.st_size >= 0 && st.st_size <= 32 * 1024 * 1024) {
        data->len = (size_t)st.st_size;
        if (data->len < sizeof(data->small)) {
            if (pread(c.out_fd, data->bytes, data->len, 0) == st.st_size) {
                data->bytes[data->len] = 0;
                rc = 0;
            }
        } else if (!ftruncate(c.out_fd, st.st_size + 1)) {
            /* Extend the anonymous capture for a terminator even on a page boundary. */
            void *p = mmap(NULL, data->len + 1, PROT_READ | PROT_WRITE, MAP_PRIVATE, c.out_fd, 0);
            if (p != MAP_FAILED) {
                data->bytes = p;
                rc = 0;
            }
        }
    }
    capture_close(&c);
    return rc;
}

/* All four views (status, diff, check and log) use the same root-relative
 * pathspecs. Revisions and options always precede the path separator. */
static int repo_scoped(const char *const cmd[], const struct repo_options *opts,
                       struct repo_data *data, bool check) {
    if (!opts->npaths) return repo_git(cmd, data, check);
    const char *args[24 + COUNT(opts->pathspecs)];
    size_t n = 0;
    while (cmd[n]) {
        if (n + opts->npaths + 2 >= COUNT(args)) return DEFER;
        args[n] = cmd[n];
        ++n;
    }
    if (strcmp(args[n - 1], "--")) args[n++] = "--";
    for (size_t i = 0; i < opts->npaths; ++i) args[n++] = opts->pathspecs[i];
    args[n] = NULL;
    return repo_git(args, data, check);
}

static void repo_paths(const struct repo_options *opts, struct output *out) {
    if (!opts->npaths) return;
    append(out, out->json ? ",\"pathspecs\":[" : "paths [");
    for (size_t i = 0; i < opts->npaths; ++i) {
        if (i) append(out, ",");
        write_json_string(out, opts->pathspecs[i]);
    }
    append(out, out->json ? "]" : "]\n");
}

static int repo_line(const char *const cmd[], char *dest, size_t capacity) {
    REPO_DATA(data);
    int rc = repo_git(cmd, &data, false);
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

/* Ask for the root and both commit objects in one Git invocation. --revs-only
 * can silently drop an unknown revision, so require exactly two full IDs. */
static int repo_resolve(const char *path, const char *range, char root[PATH_MAX], struct repo_range *refs) {
    if (!range) {
        const char *cmd[] = {"git", "-C", path, "rev-parse", "--show-toplevel", NULL};
        return repo_line(cmd, root, PATH_MAX);
    }
    const char *sep = strstr(range, "..");
    if (!sep || sep == range || strchr(range, '\n')) return DEFER;
    int dots = sep[2] == '.' ? 3 : 2;
    if (!sep[dots] || sep[dots] == '.') return DEFER;
    char base[PATH_MAX], head[PATH_MAX];
    if ((size_t)(sep - range) + sizeof("^{commit}") > sizeof(base) ||
        strlen(sep + dots) + sizeof("^{commit}") > sizeof(head)) return DEFER;
    snprintf(base, sizeof(base), "%.*s^{commit}", (int)(sep - range), range);
    snprintf(head, sizeof(head), "%s^{commit}", sep + dots);
    const char *cmd[] = {"git", "-C", path, "rev-parse", "--show-toplevel", "--revs-only",
                         "--end-of-options", base, head, NULL};
    char data[PATH_MAX + 132], *cursor = data;
    int rc = repo_line(cmd, data, sizeof(data));
    if (rc) return rc;
    const char *directory = strsep(&cursor, "\n");
    if (*directory != '/' || strlen(directory) >= PATH_MAX) return DEFER;
    if (!realpath(path, root) || strchr(root, '\n')) return DEFER;
    strcpy(root, directory);
    for (int i = 0; i < 2; ++i) {
        const char *oid = strsep(&cursor, "\n");
        if (!oid) return DEFER;
        size_t digits = strspn(oid, "0123456789abcdef");
        if ((digits != 40 && digits != 64) || oid[digits]) return DEFER;
        strcpy(i ? refs->head : refs->base, oid);
    }
    if (cursor) return DEFER;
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

static bool repo_files(struct repo_data *data, long limit, bool json,
                       struct repo_stats *stats, struct output *out) {
    size_t length = data->offset ? data->offset - 1 : data->len;
    char *p = data->bytes, *end = p + length;
    if (length && end[-1] != 0) return false;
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

static bool repo_diagnostic(struct repo_data *data, long limit, struct output *preview, bool *truncated) {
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
            append_bytes(preview, (const char *)start, (size_t)(p - start));
            ++chars;
        }
    }
    size_t len = data->len;
    if (len && data->bytes[len - 1] == '\n') --len;
    *truncated = preview->size != len || memcmp(output_text(preview), data->bytes, len);
    return !preview->overflow;
}

/* For a short preview of a large index, let Git order the full statistics
 * first. Accept a restricted patch only if its NUL-delimited file rows
 * (including counts and order) exactly match the visible prefix. */
static int repo_patch_page(const char *const cmd[], long limit, struct repo_data *stats,
                           struct repo_data *patch) {
    struct repo_options page = {0};
    const char *p = stats->bytes, *end = p + stats->len;
    char names[16384];
    size_t used = 0;
    for (long i = 0; i < limit; ++i) {
        if (p >= end || page.npaths == COUNT(page.pathspecs)) return DEFER;
        const char *tab = strchr(p, '\t');
        if (!tab || !(tab = strchr(tab + 1, '\t')) || !tab[1]) return DEFER; /* rename or copy */
        int n = snprintf(names + used, sizeof(names) - used, ":(top,literal)%s", tab + 1);
        if (n < 0 || (size_t)n >= sizeof(names) - used) return DEFER;
        page.pathspecs[page.npaths++] = names + used;
        used += (size_t)n + 1;
        p = tab + 1 + strlen(tab + 1) + 1;
    }
    if (p >= end) return DEFER;
    int rc = repo_scoped(cmd, &page, patch, false);
    if (rc) return rc;
    size_t prefix = (size_t)(p - stats->bytes);
    if (patch->len <= prefix || patch->bytes[prefix] || memcmp(stats->bytes, patch->bytes, prefix))
        return DEFER;
    return 0;
}

static int repo_whitespace(const char *root, const char *spec, const struct repo_options *opts,
                           struct repo_data *check) {
    const char *cmd[] = {"git", "-C", root, "-c", "diff.autoRefreshIndex=false", "diff",
                         "--no-color", "--no-ext-diff", "--no-textconv", "--no-relative",
                         "--check", spec ? spec : "--", spec ? "--" : NULL, NULL};
    return repo_scoped(cmd, opts, check, true);
}

static int repo_diff(const char *root, const char *name, const char *spec, const struct repo_options *opts,
                     bool json, struct output *out, bool *passed, struct repo_data *patch, struct repo_data *check) {
    long limit = opts->limit;
    char unified[40];
    const char *cmd[] = {"git", "-C", root, "-c", "diff.autoRefreshIndex=false", "diff",
                         "--no-color", "--no-ext-diff", "--no-textconv", "--no-relative",
                         NULL, NULL, NULL, NULL, NULL, NULL, NULL, NULL};
    const int options = COUNT(cmd) - 8;
    int n = options;
    cmd[n++] = "--numstat";
    cmd[n++] = "-z";
    REPO_DATA(data);
    if (patch && opts->patch_page) {
        cmd[n] = "--submodule=short";
        cmd[n + 1] = spec;
        cmd[n + 2] = "--";
        int rc = repo_scoped(cmd, opts, &data, false);
        if (rc) return rc;
    }
    if (patch) {
        snprintf(unified, sizeof(unified), "--unified=%ld", opts->context);
        cmd[n++] = unified;
        cmd[n++] = "--submodule=short";
        if (opts->locations) cmd[n++] = "--inter-hunk-context=0";
    }
    if (spec) cmd[n++] = spec;
    cmd[n] = "--";
    struct repo_data *table = patch ? patch : &data;
    int rc = DEFER;
    if (patch && opts->patch_page) {
        rc = repo_patch_page(cmd, limit, &data, patch);
        if (!rc) table = &data;
    }
    if (rc == DEFER) rc = repo_scoped(cmd, opts, table, false);
    if (rc) return rc;
    if (patch && patch->len) {
        const char *split = memmem(patch->bytes, patch->len, "\0\0", 2);
        if (!split) return DEFER;
        patch->offset = (size_t)(split - patch->bytes) + 2;
    }
    struct repo_stats stats = {0};
    OUTPUT_BUFFER(files);
    OUTPUT_BUFFER(preview);
    if (!repo_files(table, limit, json, &stats, &files)) return DEFER;
    bool truncated = false;
    if (stats.count && !check) {
        check = &data;
        rc = repo_whitespace(root, spec, opts, check);
        if (rc) return rc;
    }
    if (check && ((check->status && !check->len) || !repo_diagnostic(check, limit, &preview, &truncated)))
        return DEFER;
    bool ok = !check || check->status == 0;
    *passed &= ok;
    if (json) {
        append(out, "{\"scope\":");
        write_json_string(out, name);
        append(out, ",\"passed\":%s,\"files_total\":%zu,\"added\":%" PRIu64 ",\"deleted\":%" PRIu64
                    ",\"files\":[", ok ? "true" : "false", stats.count, stats.added, stats.deleted);
        append_bytes(out, output_text(&files), files.size);
        append(out, "],\"diagnostics\":");
        write_json_string(out, output_text(&preview));
        append(out, ",\"diagnostics_truncated\":%s}", truncated ? "true" : "false");
    } else if (opts->brief && ok) {
        if (stats.count)
            append(out, "PASS %s %zu %s +%" PRIu64 " -%" PRIu64 "\n", name, stats.count,
                   stats.count == 1 ? "file" : "files", stats.added, stats.deleted);
    } else {
        append(out, "%s  %s  %zu files  +%" PRIu64 " -%" PRIu64 "\n", ok ? "PASS" : "FAIL",
               name, stats.count, stats.added, stats.deleted);
        append_bytes(out, output_text(&files), files.size);
        if (stats.count > (size_t)limit) append(out, "  … %zu more files\n", stats.count - (size_t)limit);
        if (preview.size) {
            append(out, "%s\n", output_text(&preview));
            if (truncated) append(out, "  … additional diagnostics available with --save\n");
        }
    }
    return out->overflow ? DEFER : 0;
}

static int repo_check(int id, int argc, char **argv, bool json, struct output *out) {
    struct repo_options opts;
    if (!repo_options(id, argc, argv, &opts)) return DEFER;
    char root[PATH_MAX];
    struct repo_range refs = {0};
    int rc = repo_resolve(opts.path, opts.range, root, &refs);
    if (rc) return rc;
    out->capacity = 8192;
    out->json = json;
    OUTPUT_BUFFER(groups);
    bool passed = true;
    rc = repo_diff(root, opts.range ? opts.range : "staged", opts.range ? refs.spec : "--cached",
                   &opts, json, &groups, &passed, NULL, NULL);
    if (rc) return rc;
    if (!opts.staged && !opts.range) {
        if (json) append(&groups, ",");
        rc = repo_diff(root, "unstaged", NULL, &opts, json, &groups, &passed, NULL, NULL);
        if (rc) return rc;
    }
    if (json) {
        append(out, "{\"root\":");
        write_json_string(out, root);
        append(out, ",\"passed\":%s,\"revisions\":{", passed ? "true" : "false");
        if (opts.range) append(out, "\"base\":\"%s\",\"head\":\"%s\"", refs.base, refs.head);
        append(out, "},\"diffs\":[");
    } else {
        repo_paths(&opts, out);
        if (!groups.size) append(out, "PASS 0 files\n");
    }
    append_bytes(out, output_text(&groups), groups.size);
    if (json) {
        append(out, "]");
        repo_paths(&opts, out);
        append(out, "}\n");
    }
    return passed ? 0 : 1;
}

#ifdef COPS_JANSSON
struct repo_change {
    char code[3];
    const char *path, *old;
};

/* Walk the captured porcelain records without a JSON object per path. */
static int repo_next_change(char **cursor, const char *end, json_t *branch, struct repo_change *change) {
    while (*cursor < end) {
        char *row = repo_record(cursor, end);
        if (!strncmp(row, "# branch.", 9)) {
            if (!branch) continue;
            char *key = row + 9, *value = strchr(key, ' ');
            if (!value || json_object_setn_new(branch, key, (size_t)(value - key), json_string(value + 1)))
                return -1;
            continue;
        }
        if (!row[0] || row[1] != ' ') continue;
        const char *path = row + 2;
        *change = (struct repo_change){.code = "??"};
        if (row[0] != '?') {
            int fields = row[0] == '1' ? 8 : row[0] == '2' ? 9 : row[0] == 'u' ? 10 : 0;
            if (!fields) continue;
            if (strlen(path) < 3 || path[2] != ' ') return -1;
            memcpy(change->code, path, 2);
            for (int i = 1; i < fields; ++i) {
                path = strchr(path, ' ');
                if (!path) return -1;
                ++path;
            }
            if (row[0] == '2' && !(change->old = repo_record(cursor, end))) return -1;
        }
        change->path = path;
        return 1;
    }
    return 0;
}

static bool repo_add_change(json_t *changes, const struct repo_change *row) {
    json_auto_t *entry = json_pack("{s:s,s:s}", "status", row->code, "path", row->path);
    return entry && (!row->old || !json_object_set_new(entry, "original_path", json_string(row->old))) &&
           !json_array_append(changes, entry);
}

static bool repo_status(struct repo_data *data, long limit, json_t *branch, json_t *changes, int *count) {
    char *p = data->bytes, *end = p + data->len;
    if (data->len && end[-1] != 0) return false;
    struct repo_change row;
    int rc;
    while ((rc = repo_next_change(&p, end, branch, &row)) > 0)
        if (++*count <= limit && !repo_add_change(changes, &row)) return false;
    return !rc;
}

static bool repo_worktrees(struct repo_data *data, long limit, json_t *trees, int *count) {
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
    out->capacity = 8192;
    out->json = json;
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
    REPO_DATA(data);
    int nchanges = 0, ntrees = 0;
    json_auto_t *branch = json_object(), *changes = json_array(), *trees = json_array(), *files = json_array();
    if (!branch || !changes || !trees || !files) return DEFER;
    const char *status_cmd[] = {"git", "-C", root, "status", "--porcelain=v2", "--branch", "-z",
                                "--untracked-files=normal", NULL};
    rc = repo_git(status_cmd, &data, false);
    if (rc) return rc;
    if (!repo_status(&data, opts.limit, branch, changes, &nchanges)) return DEFER;
    const char *tree_cmd[] = {"git", "-C", root, "worktree", "list", "--porcelain", "-z", NULL};
    rc = repo_git(tree_cmd, &data, false);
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
        render_ascii_json(out, pretty.bytes);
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
