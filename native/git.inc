/* Keep each result aligned with a single input, including repeated refs.
 * The path after a colon can contain characters that would denote a range. */
static bool git_single_object(const char *ref) {
    if (*ref == '^') return false;
    for (const char *p = ref; *p && *p != ':'; ++p)
        if ((p[0] == '.' && p[1] == '.') || (p[0] == '^' && p[1] && strchr("@!-", p[1]))) return false;
    return true;
}

static int git_object_list(const char *value, int count, bool json, struct output *out) {
    out->capacity = 8192;
    out->json = json;
    if (json) append(out, "{\"shas\":[");
    for (int i = 0; i < count; ++i) {
        size_t n = strspn(value, "0123456789abcdef");
        if ((n != 40 && n != 64) || value[n] != (i + 1 < count ? '\n' : '\0')) return DEFER;
        if (json) append(out, "%s\"%.*s\"", i ? "," : "", (int)n, value);
        else append(out, "%.*s\n", (int)n, value);
        value += n + 1;
    }
    if (json) append(out, "]}\n");
    return 0;
}

/* Ask Git itself so worktrees, packed refs and SHA-256 repositories retain Git semantics. */
static int git_scalar(int id, int argc, char **argv, bool json, struct output *out) {
    enum { MAX_REFS = 256 };
    if (argc > (id == 37 ? MAX_REFS : id == 38 ? 1 : 0)) return DEFER;
    bool batch = argc > 1;
    const char *ref = argc ? argv[0] : "HEAD";
    for (int i = 0; i < argc; ++i)
        if (!*argv[i] || argv[i][0] == '-' || !valid_utf8(argv[i])) return DEFER;
    static const char *const labels[] = {"root", "branch", "upstream", "origin", "sha", "count"};
    const char *field = labels[id - 33];
    const char *cmd[MAX_REFS + 6] = {"git"};
    switch (id) {
    case 33:
        cmd[1] = "rev-parse";
        cmd[2] = "--show-toplevel";
        break;
    case 34:
        cmd[1] = "branch";
        cmd[2] = "--show-current";
        break;
    case 35:
        cmd[1] = "rev-parse";
        cmd[2] = "--abbrev-ref";
        cmd[3] = "@{upstream}";
        break;
    case 36:
        cmd[1] = "remote";
        cmd[2] = "get-url";
        cmd[3] = "origin";
        break;
    case 37:
        cmd[1] = "rev-parse";
        cmd[2] = batch ? "--revs-only" : "--verify";
        cmd[3] = "--end-of-options";
        cmd[4] = ref;
        if (batch) {
            for (int i = 0; i < argc; ++i) {
                if (!git_single_object(argv[i])) {
                    fputs("cops: expected one object ID per revision\n", stderr);
                    return 2;
                }
                cmd[4 + i] = argv[i];
            }
            cmd[4 + argc] = "--";
        }
        break;
    case 38:
        cmd[1] = "rev-list";
        cmd[2] = "--count";
        cmd[3] = "--end-of-options";
        cmd[4] = ref;
        cmd[5] = "--";
        break;
    default:
        return DEFER;
    }
    struct capture cap;
    int result = capture_argv(cmd, NULL, true, 30000, &cap);
    if (result == 124) return capture_timeout(cmd, 30);
    if (result) return result;
    result = DEFER;
    if (cap.status < 0) goto done;
    bool success = cap.status == 0;
    char value[MAX_REFS * 65 + 2];
    ssize_t size = pread(success ? cap.out_fd : cap.err_fd, value, sizeof(value) - 1, 0);
    if (size < 0 || size == (ssize_t)sizeof(value) - 1) goto done;
    value[size] = 0;
    if (!valid_utf8(value) || (size_t)size != strlen(value)) goto done;
    char *s = value;
    if (!success || id >= 37) {
        while (*s && isspace((unsigned char)*s))
            ++s;
        while (value + size > s && isspace((unsigned char)value[size - 1]))
            value[--size] = 0;
    } else if (size && value[size - 1] == '\n')
        value[--size] = 0;
    if (!success) {
        if (strlen(s) > 1200) goto done;
        fprintf(stderr, "cops: %s %s %s: %s\n", cmd[0], cmd[1], cmd[2], *s ? s : "command failed");
        result = 2;
        goto done;
    }
    if (batch) {
        result = git_object_list(s, argc, json, out);
        goto done;
    }
    if (id == 38 && (!*s || strspn(s, "0123456789") != strlen(s))) goto done;
    if (json) {
        append(out, "{\"%s\":", field);
        if (id == 38)
            append(out, "%s", s);
        else
            write_json_string(out, s);
        append(out, "}\n");
    } else if (id != 34 || *s)
        append(out, "%s\n", s);
    result = 0;
done:
    capture_close(&cap);
    return result;
}
