#include <sys/statvfs.h>
#include "disk.inc"

static int disk_read(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    const char *path = NULL;
    bool quick = false;
    long limit = 20;
    double timeout = 30;
    for (int i = 0; i < argc; ++i) {
        const char *value = numeric_option(argc, argv, &i, 'n', "--limit");
        if (value) {
            if (!positive(value, &limit)) return DEFER;
        } else if (!strcmp(argv[i], "--timeout") || !strncmp(argv[i], "--timeout=", 10)) {
            value = argv[i] + 9;
            if (*value) ++value;
            else if (++i < argc) value = argv[i];
            if (!positive_seconds(value, &timeout) || timeout < 0.001 || timeout > INT_MAX / 1000) return DEFER;
        } else if (!strcmp(argv[i], "-f") || !strcmp(argv[i], "--filesystem")) quick = true;
        else if (!strcmp(argv[i], "--json")) json = true;
        else if (*argv[i] == '-' || *argv[i] == '~' || path) return DEFER;
        else path = argv[i];
    }
    int64_t deadline = clock_ms() + (int)(timeout * 1000);
    char name[PATH_MAX];
    struct statvfs fs;
    struct stat st;
    if (!realpath(path && *path ? path : ".", name) || !valid_utf8(name) || statvfs(name, &fs) ||
        stat(name, &st) || !fs.f_frsize || fs.f_bfree > fs.f_blocks ||
        fs.f_blocks > UINTMAX_MAX / fs.f_frsize || fs.f_bavail > UINTMAX_MAX / fs.f_frsize)
        return DEFER;
    uintmax_t unit = fs.f_frsize, total = fs.f_blocks * unit;
    uintmax_t used = total - fs.f_bfree * unit, available = fs.f_bavail * unit;
    out->json = json;
    out->capacity = 8192;
    int rc = 0;
    if (json) {
        append(out, "{\"path\":");
        write_json_string(out, name);
        append(out, ",\"filesystem\":{\"total_bytes\":%ju,\"used_bytes\":%ju,\"free_bytes\":%ju}",
               total, used, available);
    } else if (quick) append(out, "%ju free %ju used %ju total bytes\n", available, used, total);
    else append(out, "Filesystem %s: {\"total_bytes\": %ju, \"used_bytes\": %ju, \"free_bytes\": %ju}\n",
                name, total, used, available);
    if (!quick) {
        int64_t left = deadline - clock_ms();
        rc = disk_children(out, name, limit, left > 0 ? (int)left : 0);
        if (rc == DEFER) return rc;
    }
    if (json) {
        if (S_ISREG(st.st_mode)) {
            append(out, ",\"file\":");
            write_json_string(out, name);
        }
        append(out, "}\n");
    }
    return rc;
}

/* Names with equal times sort in byte order only under C collation. */
static bool byte_collation(void) {
    const char *locale = getenv("LC_ALL");
    if (!locale || !*locale) locale = getenv("LC_COLLATE");
    if (!locale || !*locale) locale = getenv("LANG");
    return !locale || !*locale || !strcmp(locale, "C") || !strcmp(locale, "POSIX") ||
           !strcasecmp(locale, "C.UTF-8") || !strcasecmp(locale, "C.utf8");
}

/* Keep the external command if the caller selected a different ls,
 * including a wrapper on PATH. */
static bool system_ls(void) {
    struct stat bin, found;
    if (stat("/usr/bin/ls", &bin)) return false;
    const char *path = getenv("PATH");
    if (!path) path = "/bin:/usr/bin";
    for (;;) {
        size_t len = strcspn(path, ":");
        char file[PATH_MAX];
        if (!len || len + 4 > sizeof(file)) return false;
        memcpy(file, path, len);
        memcpy(file + len, "/ls", 4);
        if (!stat(file, &found))
            return bin.st_dev == found.st_dev && bin.st_ino == found.st_ino && !access(file, X_OK);
        if (!path[len]) return false;
        path += len + 1;
    }
}

struct recent_entry {
    int64_t ns;
    off_t size;
    mode_t mode;
    char name[NAME_MAX + 1];
};

static bool latest_stat(int fd, const char *name, struct recent_entry *entry) {
    struct stat st;
    if (fstatat(fd, name, &st, AT_SYMLINK_NOFOLLOW) ||
        st.st_mtim.tv_sec < INT64_MIN / 1000000000 ||
        st.st_mtim.tv_sec >= INT64_MAX / 1000000000) return false;
    entry->ns = (int64_t)st.st_mtim.tv_sec * 1000000000 + st.st_mtim.tv_nsec;
    entry->size = st.st_size;
    entry->mode = st.st_mode;
    return true;
}

static void latest_row(struct output *out, bool json, bool comma, const char *name,
                       const struct recent_entry *details) {
    if (json && comma) append(out, ",");
    if (details) {
        file_metadata(out, json, details->ns, details->size, details->mode);
        append(out, json ? ",\"name\":" : " ");
    }
    if (json || !py_printable(name)) write_json_string(out, name);
    else append(out, "%s", name);
    if (!json) append(out, "\n");
    else if (details) append(out, "}");
}

/* ls -t normally sorts and prints the entire directory. In a short page we
 * can keep just the requested names and reuse the same lstat for -l. Without
 * byte collation, defer before writing if equal times could affect the page. */
static int latest_page(const char *const cmd[], const char *dir, size_t limit, bool all, bool details,
                       bool bytewise, bool json, struct output *out) {
    DIR *folder = opendir(dir);
    if (!folder) return DEFER;
    struct recent_entry *page = calloc(limit, sizeof(*page));
    int rc = DEFER;
    size_t count = 0, ties = 0;
    int64_t omitted = INT64_MIN; /* Newest time left off the page. */
    int64_t until = clock_ms() + 30000;
    if (!page) goto done;
    for (;;) {
        errno = 0;
        struct dirent *entry = readdir(folder);
        if (!entry) {
            if (errno) goto done;
            break;
        }
        const char *name = entry->d_name;
        if (*name == '.' && (!all || !strcmp(name, ".") || !strcmp(name, ".."))) continue;
        struct recent_entry item;
        if (!latest_stat(dirfd(folder), name, &item)) goto done;
        /* A checkout can give every file the same timestamp. Let ls order it
         * immediately instead of scanning the entire directory twice. */
        if (!bytewise && count && item.ns == page[0].ns && ++ties == 3) goto done;
        if (clock_ms() >= until) {
            rc = capture_timeout(cmd, 30);
            goto done;
        }
        size_t pos = count;
        while (pos && (page[pos - 1].ns < item.ns ||
               (page[pos - 1].ns == item.ns && strcmp(name, page[pos - 1].name) < 0))) --pos;
        if (count == limit) {
            int64_t ns = pos == limit ? item.ns : page[limit - 1].ns;
            if (ns > omitted) omitted = ns;
        }
        if (pos == limit) continue;
        if (strlen(name) > NAME_MAX) goto done;
        if (count < limit) ++count;
        memmove(page + pos + 1, page + pos, (count - pos - 1) * sizeof(*page));
        strcpy(item.name, name);
        page[pos] = item;
    }
    for (size_t i = 0; i < count; ++i) {
        int64_t next = i + 1 < count ? page[i + 1].ns : omitted;
        if (!valid_utf8(page[i].name) || (!bytewise && page[i].ns == next)) goto done;
    }
    if (json) append(out, details ? "{\"entries\":[" : "{\"names\":[");
    for (size_t i = 0; i < count; ++i) {
        const struct recent_entry *e = page + i;
        latest_row(out, json, i != 0, e->name, details ? e : NULL);
    }
    if (json) append(out, "]}\n");
    rc = 0;
done:
    free(page);
    closedir(folder);
    return rc;
}

/* Keep ls collation and wrapper order. Only stat the requested page for -l. */
static int fs_latest_names(struct capture *c, long limit, const char *dir, bool json, struct output *out) {
    FILE *stream = fdopen(c->out_fd, "r");
    if (!stream) return DEFER;
    c->out_fd = -1; /* fclose owns the descriptor now. */
    int fd = dir ? open(dir, O_RDONLY | O_DIRECTORY | O_CLOEXEC) : -1;
    if (dir && fd < 0) { fclose(stream); return DEFER; }
    if (json) append(out, dir ? "{\"entries\":[" : "{\"names\":[");
    int rc = 0;
    char *name = NULL;
    size_t cap = 0;
    for (long i = 0; i < limit && !out->overflow; ++i) {
        if (getdelim(&name, &cap, '\0', stream) < 0) {
            if (!feof(stream)) rc = DEFER;
            break;
        }
        struct recent_entry item;
        if (!valid_utf8(name) || (dir && (strchr(name, '/') || !latest_stat(fd, name, &item)))) {
            rc = DEFER;
            break;
        }
        latest_row(out, json, i != 0, name, dir ? &item : NULL);
    }
    if (json) append(out, "]}\n");
    free(name);
    if (fd >= 0) close(fd);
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

/* Both Git and ripgrep supply NUL-delimited paths. Count in the pipe,
 * without materializing listings on disk or in the output buffer. */
static void count_path_bytes(void *context, const char *bytes, size_t size) {
    uintmax_t *count = context;
    *count += block_count(bytes, size, '\0');
}

static int count_paths(const char *const cmd[], bool git, bool json, struct output *out) {
    int input = capture_fd(open("/dev/null", O_RDONLY | O_CLOEXEC));
    if (input < 0) return DEFER;
    struct capture c;
    uintmax_t count = 0;
    struct capture_sink sink = {.context = &count, .out = count_path_bytes};
    int rc = capture_argv_input(cmd, NULL, true, -1, input, &sink, &c);
    close(input);
    if (rc) return rc;
    if (git) {
        struct stat st;
        if (c.status || fstat(c.err_fd, &st) || st.st_size) rc = DEFER;
    } else rc = fs_scan_status(&c, true);
    capture_close(&c);
    if (!rc) append(out, json ? "{\"count\":%ju}\n" : "%ju\n", count);
    return rc;
}

static int fs_scan(int id, int argc, char **argv, bool json, struct output *out) {
    const bool count = id == 120;
    const char *dir = ".";
    long limit = 5;
    int operands = 0;
    bool options = true, details = false, all = false;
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
            if (!count && !strcmp(argv[i], "--long")) { details = true; continue; }
            if (!count && !strcmp(argv[i], "--all")) { all = true; continue; }
            if (!count && argv[i][0] == '-' && argv[i][1] &&
                !argv[i][1 + strspn(argv[i] + 1, "al")]) {
                details |= strchr(argv[i], 'l') != NULL;
                all |= strchr(argv[i], 'a') != NULL;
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
    if (count) {
        /* Two links usually indicate a leaf directory. Use that only as a
         * scheduling hint. Ripgrep still performs the full traversal. */
        const char *const rg[] = {"rg", "--no-config", "--files", "--null",
                                  info.st_nlink == 2 ? "-j1" : "-j0", "--", dir, NULL};
        return count_paths(rg, false, json, out);
    }
    size_t len = strlen(dir);
    while (len && dir[len - 1] == '/') --len;
    char *with_slash = malloc(len + 2);
    if (!with_slash) return DEFER;
    memcpy(with_slash, dir, len);
    memcpy(with_slash + len, "/", 2);
    const char *ls[] = {"ls", "-1t", "--zero", "--", with_slash, NULL, NULL};
    if (all) {
        ls[3] = "-A";
        ls[4] = "--";
        ls[5] = with_slash;
    }
    out->capacity = 8192;
    out->json = json;
    if (limit <= 128 && system_ls()) {
        bool bytewise = byte_collation();
        int rc = latest_page(ls, with_slash, (size_t)limit, all, details, bytewise, json, out);
        if (bytewise || rc != DEFER) {
            free(with_slash);
            return rc;
        }
    }
    struct capture c;
    int rc = capture_argv(ls, NULL, false, 30000, &c);
    if (rc == 124) rc = capture_timeout(ls, 30);
    if (!rc) {
        rc = fs_scan_status(&c, false);
        if (!rc) rc = fs_latest_names(&c, limit, details ? with_slash : NULL, json, out);
        capture_close(&c);
    }
    free(with_slash);
    return rc;
}
