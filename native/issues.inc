#ifdef COPS_JANSSON
#include <libgen.h>

static const char *const issue_fields[] = {"body", "title", "state", "labels", "assignees", "dates"};
static const char *const issue_dates[] = {"createdAt", "updatedAt", "closedAt"};

static bool issue_cell(struct output *out, json_t *value, bool json, bool tsv) {
    if (!json_is_string(value) && !json_is_null(value)) return false;
    if (json) return render_value(out, value, true, 0);
    if (json_is_null(value)) return true;
    const char *s = json_string_value(value);
    if (strlen(s) != json_string_length(value)) return false;
    if (!tsv) {
        append(out, "%s", s);
        return !out->overflow;
    }
    for (; *s && !out->overflow; ++s) {
        switch (*s) {
        case '\\': append(out, "\\\\"); break;
        case '\t': append(out, "\\t"); break;
        case '\r': append(out, "\\r"); break;
        case '\n': append(out, "\\n"); break;
        default: append(out, "%c", *s);
        }
    }
    return !out->overflow;
}

static int issue_projection(int id, json_t *doc, bool json, struct output *out) {
    if (!json_is_object(doc)) return DEFER;
    if (id == 75) {
        if (json) append(out, "{\"rows\":[{");
        for (size_t i = 0; i < COUNT(issue_dates); ++i) {
            if (i) append(out, "%s", json ? "," : "\t");
            if (json) append(out, "\"%s\":", issue_dates[i]);
            if (!issue_cell(out, json_object_get(doc, issue_dates[i]), json, true)) return DEFER;
        }
        append(out, "%s\n", json ? "}]}" : "");
        return 0;
    }

    const char *field = issue_fields[id - 70];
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
            if (!issue_cell(out, cell, json, true)) return DEFER;
            if (!json) append(out, "\n");
        }
        if (json) append(out, "]}\n");
        return 0;
    }
    if (!issue_cell(out, value, json, false)) return DEFER;
    if (json) append(out, "}\n");
    else if (!json_is_null(value)) append(out, "\n");
    return json_is_null(value) ? 1 : 0;
}

/* Run the reference renderer on an already fetched response. In particular, a
 * body exceeding the preview budget must not make a second GitHub request. */
static int issue_compatibility(int id, const char *number, const char *repo, bool json,
                               struct capture *c) {
    int fd = c->status ? c->err_fd : c->out_fd;
    char *exe = realpath("/proc/self/exe", NULL);
    char *script = NULL;
    if (!exe) goto fail;
    char *build_dir = dirname(exe);
    if (asprintf(&script, "%s/cops.py", dirname(build_dir)) < 0) goto fail;
    if (lseek(fd, 0, SEEK_SET) < 0 || dup2(fd, STDIN_FILENO) < 0) goto fail;
    execl(script, script, "--_captured-issue", issue_fields[id - 70], json ? "json" : "text",
           c->status ? "error" : "ok", number, repo, (char *)NULL);
fail:
    perror("cops");
    free(script);
    free(exe);
    return 2;
}

static int issue_error(int fd) {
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
    fprintf(stderr, "cops: gh issue view: %s\n", *s ? s : "command failed");
    return 2;
}

static int issue_read(int id, int argc, char **argv, bool json, struct output *out) {
    const char *repo = NULL;
    long number = 0;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (!strcmp(arg, "--json"))
            json = true;
        else if (!strcmp(arg, "-R") || !strcmp(arg, "--repo")) {
            if (++i == argc || *argv[i] == '-') return DEFER;
            repo = argv[i];
        } else if (!strncmp(arg, "--repo=", 7))
            repo = arg + 7;
        else if (!strncmp(arg, "-R", 2))
            repo = arg + 2 + (arg[2] == '=');
        else if (number || strlen(arg) > 32 || !positive(*arg == '+' ? arg + 1 : arg, &number))
            return DEFER;
    }
    if (!number) return DEFER;
    char number_arg[32];
    snprintf(number_arg, sizeof(number_arg), "%ld", number);
    const char *cmd[9] = {"gh", "issue", "view", number_arg};
    size_t n = 4;
    if (repo) {
        cmd[n++] = "-R";
        cmd[n++] = repo;
    }
    cmd[n++] = "--json";
    cmd[n] = id == 75 ? "createdAt,updatedAt,closedAt" : issue_fields[id - 70];
    struct capture c;
    int status = capture_argv(cmd, NULL, false, 30000, &c);
    if (status == 124) return capture_timeout(cmd, 30);
    if (status) return status;
    if (c.status) {
        status = issue_error(c.err_fd);
    } else {
        json_t *doc = json_loadfd(c.out_fd, JSON_DECODE_ANY | JSON_ALLOW_NUL, NULL);
        status = issue_projection(id, doc, json, out);
        json_decref(doc);
    }
    if (status == DEFER || out->overflow) {
        *out = (struct output){0};
        status = issue_compatibility(id, number_arg, repo, json, &c);
    }
    capture_close(&c);
    return status;
}
#endif
