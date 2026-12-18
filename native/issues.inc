#ifdef COPS_JANSSON

/* Each of these projections uses exactly one gh DOMAIN view request. */
static const struct gh_view {
    const char *domain, *fields;
} gh_views[] = {
    [70] = {"issue", "body"}, [71] = {"issue", "title"}, [72] = {"issue", "state"},
    [73] = {"issue", "labels"}, [74] = {"issue", "assignees"},
    [75] = {"issue", "createdAt,updatedAt,closedAt"},
    [80] = {"run", "status,conclusion"}, [81] = {"run", "jobs"}, [83] = {"run", "jobs"},
    [90] = {"pr", "body"}, [91] = {"pr", "headRefOid"}, [92] = {"pr", "baseRefName,headRefName"},
    [98] = {"pr", "state,headRefOid,mergeCommit,url"}, [99] = {"pr", "mergeCommit"}
};

static bool view_cell(struct output *out, json_t *value, bool json, bool tsv) {
    if (json_is_integer(value)) {
        append(out, "%" JSON_INTEGER_FORMAT, json_integer_value(value));
        return !out->overflow;
    }
    if (!json_is_string(value) && !json_is_null(value)) return false;
    if (json) return render_value(out, value, true, 0);
    if (json_is_null(value)) return true;
    const char *s = json_string_value(value);
    if (strlen(s) != json_string_length(value)) return false;
    if (!tsv) {
        append_bytes(out, s, json_string_length(value));
        return !out->overflow;
    }
    while (*s && !out->overflow) {
        size_t n = strcspn(s, "\\\t\r\n");
        if (n) append_bytes(out, s, n);
        s += n;
        if (!*s) break;
        switch (*s++) {
        case '\\': append(out, "\\\\"); break;
        case '\t': append(out, "\\t"); break;
        case '\r': append(out, "\\r"); break;
        case '\n': append(out, "\\n"); break;
        }
    }
    return !out->overflow;
}

static bool view_row(struct output *out, json_t *row, const char *fields, bool json) {
    char names[64];
    if (!json_is_object(row) || strlen(fields) >= sizeof(names)) return false;
    if (json) append(out, "{");
    char *rest = strcpy(names, fields);
    while (rest) {
        char *name = strsep(&rest, ",");
        if (json) append(out, "\"%s\":", name);
        if (!view_cell(out, json_object_get(row, name), json, true)) return false;
        if (rest) append(out, json ? "," : "\t");
    }
    append(out, json ? "}" : "\n");
    return !out->overflow;
}

static int run_projection(int id, json_t *jobs, bool json, struct output *out) {
    if (!json_is_array(jobs)) return DEFER;
    if (json) append(out, id == 83 ? "{\"rows\":[" : "{\"jobs\":[");
    size_t i, j;
    json_t *job, *step;
    json_array_foreach(jobs, i, job) {
        if (json && i) append(out, ",");
        if (id == 83) {
            if (!view_row(out, job, "name,status,conclusion", json)) return DEFER;
            continue;
        }
        if (json) append(out, "{\"name\":");
        if (!view_cell(out, json_object_get(job, "name"), json, true)) return DEFER;
        append(out, json ? ",\"steps\":[" : "\n");
        json_t *steps = json_object_get(job, "steps");
        if (steps && !json_is_null(steps)) {
            if (!json_is_array(steps)) return DEFER;
            json_array_foreach(steps, j, step) {
                if (!json) append(out, "\t");
                else if (j) append(out, ",");
                if (!view_row(out, step, "number,name,status,conclusion", json)) return DEFER;
            }
        }
        if (json) append(out, "]}");
    }
    if (json) append(out, "]}\n");
    return 0;
}

static int pr_projection(int id, json_t *doc, bool json, struct output *out) {
    json_t *commit = json_object_get(doc, "mergeCommit");
    if (!json_is_object(commit) && !json_is_null(commit)) return DEFER;
    json_t *oid = json_object_size(commit) ? json_object_get(commit, "oid") : json_null();
    if (id == 99) {
        if (!json_is_null(oid) && !json_is_string(oid)) return DEFER;
        if (json) append(out, "{\"oid\":");
        if (!view_cell(out, oid, json, false)) return DEFER;
        if (json) append(out, "}\n");
        else if (json_string_length(oid)) append(out, "\n");
        return json_is_null(oid) ? 1 : 0;
    }
    json_t *state = json_object_get(doc, "state"), *head = json_object_get(doc, "headRefOid");
    json_t *url = json_object_get(doc, "url");
    if (!json_is_string(state) || !json_is_string(url) || (!json_is_string(head) && !json_is_null(head)) ||
        (oid && !json_is_string(oid) && !json_is_null(oid))) return DEFER;
    if (json) {
        if (!render_value(out, doc, true, 0)) return DEFER;
    } else {
        json_t *values[] = {state, head, oid ? oid : json_null(), url};
        for (size_t i = 0; i < COUNT(values); ++i) {
            if (i) append(out, "\t");
            if (!view_cell(out, values[i], false, false)) return DEFER;
        }
    }
    append(out, "\n");
    return 0;
}

static int view_projection(int id, json_t *doc, bool json, struct output *out) {
    if (!json_is_object(doc)) return DEFER;
    const char *field = gh_views[id].fields;
    if (id == 98 || id == 99) return pr_projection(id, doc, json, out);
    if (id == 81 || id == 83) return run_projection(id, json_object_get(doc, "jobs"), json, out);
    if (id == 75 || id == 80 || id == 92) {
        if (json) append(out, "{\"rows\":[");
        if (!view_row(out, doc, field, json)) return DEFER;
        if (json) append(out, "]}\n");
        return 0;
    }

    json_t *value = json_object_get(doc, field);
    if (json) append(out, "{\"%s\":", field);
    if (id == 73 || id == 74) {
        if (!json_is_array(value)) return DEFER;
        if (json) append(out, "[");
        size_t i;
        json_t *entry;
        json_array_foreach(value, i, entry) {
            if (json && i) append(out, ",");
            json_t *cell = json_object_get(entry, id == 73 ? "name" : "login");
            if (!view_cell(out, cell, json, true)) return DEFER;
            if (!json) append(out, "\n");
        }
        if (json) append(out, "]}\n");
        return 0;
    }
    if (!view_cell(out, value, json, false)) return DEFER;
    if (json) append(out, "}\n");
    else if (!json_is_null(value)) append(out, "\n");
    return json_is_null(value) ? 1 : 0;
}

struct view_selection {
    const char *columns[64];
    size_t count;
    char roots[4096];
    bool job_rows;
};

/* Build both the unique gh fields and the ordered result columns before I/O. */
static bool view_select(struct view_selection *selection, const char *field) {
    if (!*field || selection->count == COUNT(selection->columns) || !ascii(field)) return false;
    const char *s = field;
    for (int depth = 0;; ++depth) {
        if (depth >= 64) return false;
        if (depth && isdigit(*s)) {
            size_t n = strspn(s, "0123456789");
            if (n > 18) return false;
            s += n;
        } else {
            if (!isalpha(*s) && *s != '_') return false;
            do ++s; while (isalnum(*s) || *s == '_');
        }
        if (!*s) break;
        if (*s++ != '.') return false;
    }
    size_t root = strcspn(field, ".");
    bool known = false;
    for (size_t i = 0; i < selection->count; ++i) {
        const char *prev = selection->columns[i];
        if (!strcmp(prev, field)) return true;
        if (!strncmp(prev, field, root) && (!prev[root] || prev[root] == '.')) known = true;
    }
    if (!known) {
        size_t length = strlen(selection->roots);
        if (length + (selection->count != 0) + root >= sizeof(selection->roots)) return false;
        char *dest = selection->roots + length;
        if (selection->count) *dest++ = ',';
        memcpy(dest, field, root);
        dest[root] = 0;
    }
    selection->columns[selection->count++] = field;
    return true;
}

/* Project an unindexed field across each array, preserving shape and nulls. */
static bool view_path(struct output *out, json_t *v, const char *key, bool json, unsigned depth) {
    if (depth > 128 || out->overflow) return false;
    if (!v || !key) {
        if (!json && json_is_string(v)) return view_cell(out, v, false, true);
        return render_value(out, v ? v : json_null(), true, 0);
    }
    if (json_is_array(v) && !isdigit(*key)) {
        size_t i;
        json_t *item;
        append(out, "[");
        json_array_foreach(v, i, item) {
            if (i) append(out, ",");
            if (!view_path(out, item, key, true, depth + 1)) return false;
        }
        append(out, "]");
        return !out->overflow;
    }
    size_t n = strcspn(key, ".");
    if (json_is_array(v)) {
        unsigned long long i = strtoull(key, NULL, 10);
        v = i < json_array_size(v) ? json_array_get(v, (size_t)i) : NULL;
    } else v = json_object_getn(v, key, n);
    return view_path(out, v, key[n] ? key + n + 1 : NULL, json, depth + 1);
}

static int selected_view(struct output *out, const struct view_selection *selection, json_t *doc, bool json) {
    if (!json_is_object(doc)) return DEFER;
    if (json) append(out, "{");
    for (size_t i = 0; i < selection->count; ++i) {
        const char *key = selection->columns[i];
        if (!json_object_getn(doc, key, strcspn(key, "."))) return DEFER;
        if (i) append(out, json ? "," : "\t");
        if (json) append(out, "\"%s\":", key);
        if (!view_path(out, doc, key, json, 0)) return DEFER;
    }
    append(out, json ? "}\n" : "\n");
    return 0;
}

/* Run the reference renderer on an already fetched response. In particular, a
 * body exceeding the preview budget must not make a second GitHub request. */
static int captured_compatibility(int id, int argc, char **argv, bool json,
                                  struct capture *c, const char *const cmd[], bool failed) {
    int fd = failed ? c->err_fd : c->out_fd;
    /* Keep the reference entry point in diagnostics for unexpected replies. */
    char *script = sibling_path("../cops.py");
    size_t n = 0;
    while (cmd[n]) ++n;
    char **child = calloc(6 + n + (size_t)argc, sizeof(*child));
    if (!script || !child) goto fail;
    bool service = id >= 140 && id <= 146;
    char streams[64], *outcome = failed ? "error" : "ok";
    if (!failed && (service || id == 14 || id == 95)) {
        /* These commands distinguish exit statuses and use both streams.
         * Keep their byte boundary so the backend never needs to re-run them. */
        off_t size = lseek(fd, 0, SEEK_END);
        if (size < 0 || lseek(c->err_fd, 0, SEEK_SET) < 0) goto fail;
        char buf[8192];
        for (;;) {
            ssize_t got = read(c->err_fd, buf, sizeof(buf));
            if (got < 0 && errno == EINTR) continue;
            if (!got) break;
            if (got < 0 || !capture_block(fd, buf, (size_t)got)) goto fail;
        }
        snprintf(streams, sizeof(streams), "%s%d:%jd", service ? "" : "checks", c->status, (intmax_t)size);
        outcome = streams;
    }
    if (lseek(fd, 0, SEEK_SET) < 0 || dup2(fd, STDIN_FILENO) < 0) goto fail;
    char code[16], count[32];
    snprintf(code, sizeof(code), "%d", id + (json ? json_offset : 0));
    snprintf(count, sizeof(count), "%zu", n);
    child[0] = script;
    child[1] = service ? "--_captured-service" : "--_captured-gh";
    child[2] = outcome;
    child[3] = count;
    for (size_t i = 0; i < n; ++i) child[4 + i] = (char *)cmd[i];
    child[4 + n] = code;
    memcpy(child + 5 + n, argv, (size_t)argc * sizeof(*argv));
    execv(script, child);
fail:
    perror("cops");
    free(child);
    free(script);
    return 2;
}

static int view_error(int fd, const char *const cmd[]) {
    /* shlex.join quotes a repository placeholder in the diagnostic. */
    if (!strcmp(cmd[1], "api") && strchr(cmd[2], '{')) return DEFER;
    /* For extended Unicode whitespace, decoding errors or long diagnostics,
     * let Python apply strip(), replacement decoding and the character limit. */
    char buf[1202];
    ssize_t n = pread(fd, buf, sizeof(buf) - 1, 0);
    if (n < 0 || n == (ssize_t)sizeof(buf) - 1 || memchr(buf, '\0', (size_t)n)) return DEFER;
    buf[n] = 0;
    if (!ascii(buf)) return DEFER;
    const char *spaces = " \t\r\n\v\f\x1c\x1d\x1e\x1f";
    char *s = buf + strspn(buf, spaces);
    while (buf + n > s && strchr(spaces, buf[n - 1])) buf[--n] = 0;
    if (!strcmp(cmd[1], "pr") && !strcmp(cmd[2], "checks"))
        fprintf(stderr, "cops: %s\n", *s ? s : "gh pr checks returned no result");
    else fprintf(stderr, "cops: gh %s %s: %s\n", cmd[1], cmd[2], *s ? s : "command failed");
    return 2;
}

/* Paginated gh projections print one JSON array per nonempty line. */
static json_t *view_pages(const char *p, size_t size) {
    json_auto_t *result = json_array();
    const char *end = p + size;
    bool seen = false;
    while (p < end) {
        const char *line = memchr(p, '\n', (size_t)(end - p));
        if (!line) line = end;
        if (line != p) {
            json_auto_t *page = json_loadb(p, (size_t)(line - p), JSON_ALLOW_NUL, NULL);
            if (!json_is_array(page) || json_array_extend(result, page)) return NULL;
            seen = true;
        }
        p = line + (line < end);
    }
    return seen ? json_incref(result) : NULL;
}

/* json_loadfd can issue one read per byte. The private capture is already
 * complete, so parse a single range and keep the descriptor for fallback. */
static json_t *view_document(int fd, bool pages) {
    const int flags = JSON_DECODE_ANY | JSON_ALLOW_NUL;
    struct stat st;
    if (fstat(fd, &st) || st.st_size < 0 || st.st_size > 32 * 1024 * 1024) return NULL;
    if (!st.st_size) return NULL;
    size_t size = (size_t)st.st_size;
    char local[4096];
    if (size <= sizeof(local)) {
        if (pread(fd, local, size, 0) != st.st_size) return NULL;
        return pages ? view_pages(local, size) : json_loadb(local, size, flags, NULL);
    }
    void *bytes = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
    if (bytes == MAP_FAILED) return NULL;
    json_t *doc = pages ? view_pages(bytes, size) : json_loadb(bytes, size, flags, NULL);
    munmap(bytes, size);
    return doc;
}

typedef int (*gh_projection)(int, json_t *, const void *, struct output *);

#ifdef COPS_YYJSON
static json_t *project_run(int fd, int id, const void *options);
#endif

static json_t *gh_document(int id, int fd, const char *const cmd[], const void *options) {
#ifdef COPS_YYJSON
    json_t *projected = project_run(fd, id, options);
    if (projected) return projected;
#else
    (void)id;
    (void)options;
#endif
    return view_document(fd, !strcmp(cmd[1], "api") && !strcmp(cmd[2], "--paginate"));
}

static int gh_request(int id, int argc, char **argv, bool json, struct output *out,
                      const char *const cmd[], gh_projection render, const void *options) {
    struct capture c;
    int status = capture_argv(cmd, NULL, false, 30000, &c);
    if (status == 124) return capture_timeout(cmd, 30);
    if (status) return status;
    bool checks = id == 14 || id == 95;
    bool failed = c.status && !(checks && (c.status == 1 || c.status == 8));
    if (failed) {
        status = view_error(c.err_fd, cmd);
    } else {
        json_auto_t *doc = gh_document(id, c.out_fd, cmd, options);
        out->capacity = 8192;
        out->json = json;
        status = doc ? render(id, doc, options, out) : DEFER;
        if (!status && checks) status = c.status;
    }
    /* Keep the captured response available until a long preview is safe. */
    if (status == DEFER || out->overflow || (out->large && !out->json && !render_preview(out))) {
        release_output(out);
        *out = (struct output){0};
        status = captured_compatibility(id, argc, argv, json, &c, cmd, failed);
    }
    capture_close(&c);
    return status;
}

static int render_view(int id, json_t *doc, const void *options, struct output *out) {
    const struct view_selection *selection = options;
    if (id != 68) return view_projection(id, doc, out->json, out);
    if (selection->job_rows) {
        json_t *jobs = json_object_get(doc, "jobs");
        if (!json_is_array(jobs)) return DEFER;
        if (!out->json) {
            if (!view_row(out, doc, "status,conclusion", false)) return DEFER;
            return run_projection(83, jobs, false, out);
        }
        size_t i;
        json_t *job;
        json_array_foreach(jobs, i, job)
            if (!json_is_object(job)) return DEFER;
    }
    return selected_view(out, selection, doc, out->json);
}

static int view_read(int id, int argc, char **argv, bool json, struct output *out) {
    const char *repo = NULL;
    long number = 0;
    struct gh_view view = gh_views[id];
    struct view_selection selection = {0};
    bool options_after_fields = false;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (*arg == '-' && selection.count) options_after_fields = true;
        if (!strcmp(arg, "--json"))
            json = true;
        else if (!strcmp(arg, "-R") || !strcmp(arg, "--repo")) {
            if (++i == argc || *argv[i] == '-') return DEFER;
            repo = argv[i];
        } else if (!strncmp(arg, "--repo=", 7))
            repo = arg + 7;
        else if (!strncmp(arg, "-R", 2))
            repo = arg + 2 + (arg[2] == '=');
        else if (!view.domain) {
            if (strcmp(arg, "pr") && strcmp(arg, "issue") && strcmp(arg, "run")) return DEFER;
            view.domain = arg;
        } else if (!number) {
            if (strlen(arg) > 32 || !positive(*arg == '+' ? arg + 1 : arg, &number)) return DEFER;
        } else if (id != 68 || options_after_fields || !view_select(&selection, arg)) return DEFER;
    }
    if (!number) return DEFER;
    bool use_defaults = id == 68 && !selection.count;
    if (use_defaults) {
        selection.job_rows = !strcmp(view.domain, "run");
        static const char *const defaults[][8] = { GH_VIEW_DEFAULTS };
        for (size_t i = 0; i < COUNT(defaults); ++i) {
            if (strcmp(view.domain, defaults[i][0])) continue;
            for (size_t j = 1; defaults[i][j]; ++j)
                if (!view_select(&selection, defaults[i][j])) return DEFER;
        }
        if (!selection.count) return DEFER;
    }
    if (id == 68) view.fields = selection.roots;
    char number_arg[32];
    snprintf(number_arg, sizeof(number_arg), "%ld", number);
    const char *cmd[9] = {"gh", view.domain, "view", number_arg};
    size_t n = 4;
    if (repo) {
        cmd[n++] = "-R";
        cmd[n++] = repo;
    }
    cmd[n++] = "--json";
    cmd[n] = view.fields;
    return gh_request(id, argc, argv, json, out, cmd, render_view, &selection);
}

#include "issue_comments.inc"
#include "gh_contents.inc"
#include "gh_paths.inc"
#include "gh_lists.inc"
#include "gh_actions.inc"
#include "run_inspect.inc"
#endif
