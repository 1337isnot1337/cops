/* Keep directory filtering and mtime tie-breaking with the same tools as the CLI. */
static int fs_count_files(int fd, bool json, struct output *out) {
    unsigned char block[65536];
    uintmax_t count = 0;
    for (;;) {
        ssize_t n = read(fd, block, sizeof(block));
        if (n < 0 && errno == EINTR) continue;
        if (n < 0) return DEFER;
        if (!n) break;
        for (ssize_t i = 0; i < n; ++i)
            count += block[i] == '\0';
    }
    append(out, json ? "{\"count\":%ju}\n" : "%ju\n", count);
    return 0;
}

static int fs_latest_names(struct capture *c, long limit, bool json, struct output *out) {
    FILE *stream = fdopen(c->out_fd, "r");
    if (!stream) return DEFER;
    c->out_fd = -1; /* fclose owns the descriptor now. */
    if (json) append(out, "{\"names\":[");
    int rc = 0;
    char *name = NULL;
    size_t cap = 0;
    for (long i = 0; i < limit && !out->overflow; ++i) {
        if (getdelim(&name, &cap, '\0', stream) < 0) {
            if (!feof(stream)) rc = DEFER;
            break;
        }
        if (!valid_utf8(name)) {
            rc = DEFER; /* Python's surrogateescape for undecodable filename bytes. */
            break;
        }
        if (json) {
            if (i) append(out, ",");
            write_json_string(out, name);
        } else {
            if (py_printable(name))
                append(out, "%s", name);
            else
                write_json_string(out, name);
            append(out, "\n");
        }
    }
    if (json) append(out, "]}\n");
    free(name);
    fclose(stream);
    return rc;
}

/* count_paths treats stderr as an error even on exit 0 or 1, whereas ls can warn
 * on success. Complex diagnostics retain the reference UTF-8 decoding/trimming. */
static int fs_scan_status(const struct capture *c, bool count) {
    if (!count && c->status == 0) return 0;
    char buf[1202];
    ssize_t n = read(c->err_fd, buf, count ? 1200 : 1201);
    if (n < 0 || n > 1200 || memchr(buf, '\0', (size_t)n)) return DEFER;
    buf[n] = '\0';
    if (!ascii(buf)) return DEFER;
    const char *space = " \t\n\r\v\f\x1c\x1d\x1e\x1f";
    char *msg = buf + strspn(buf, space);
    while (buf + n > msg && strchr(space, buf[n - 1])) buf[--n] = '\0';
    if (count) {
        if (*msg)
            fprintf(stderr, "cops: %s\n", msg);
        else if (c->status != 0 && c->status != 1)
            fprintf(stderr, "cops: rg exited %d\n", c->status);
        else
            return 0;
    } else {
        fprintf(stderr, "cops: ls -1t --zero: %s\n", *msg ? msg : "command failed");
    }
    return 2;
}

static int fs_scan(int id, int argc, char **argv, bool json, struct output *out) {
    const bool count = id == 120;
    const char *dir = ".";
    long limit = 5;
    int operands = 0;
    bool options = true;
    for (int i = 0; i < argc; ++i) {
        if (options) {
            if (!strcmp(argv[i], "--")) {
                options = false;
                continue;
            }
            if (!strcmp(argv[i], "--json")) {
                json = true;
                continue;
            }
            if (argv[i][0] == '-' && argv[i][1]) return DEFER;
        }
        if (++operands == 1)
            dir = argv[i];
        else if (count || operands > 2 || !positive(argv[i], &limit))
            return DEFER;
    }
    struct stat info;
    if (stat(*dir ? dir : ".", &info) != 0 || !S_ISDIR(info.st_mode)) {
        if (!valid_utf8(dir)) return DEFER;
        fprintf(stderr, "cops: %s: expected a directory\n", dir);
        return 2;
    }
    char *with_slash = NULL;
    if (!count) {
        size_t len = strlen(dir);
        while (len && dir[len - 1] == '/') --len;
        with_slash = malloc(len + 2);
        if (!with_slash) return DEFER;
        memcpy(with_slash, dir, len);
        memcpy(with_slash + len, "/", 2);
    }
    const char *const rg[] = {"rg", "--no-config", "--files", "--null", "--", dir, NULL};
    const char *const ls[] = {"ls", "-1t", "--zero", "--", with_slash, NULL};
    struct capture c;
    int rc = capture_argv(count ? rg : ls, NULL, count, count ? -1 : 30000, &c);
    if (rc == 124) rc = capture_timeout(ls, 30);
    if (!rc) {
        rc = fs_scan_status(&c, count);
        if (!rc) rc = count ? fs_count_files(c.out_fd, json, out) : fs_latest_names(&c, limit, json, out);
        capture_close(&c);
    }
    free(with_slash);
    return rc;
}
