#ifdef COPS_CRYPTO

static int file_hash(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (argc != 1 || !simple_path(argv[0])) return DEFER;
    FILE *f = open_regular(argv[0]);
    if (!f) return DEFER;
    bool (*hash)(FILE *, unsigned char *) = NULL;
    void *symbol = sibling_symbol("hash.so", "cops_sha256");
    _Static_assert(sizeof(hash) == sizeof(symbol), "dlopen function pointer size");
    memcpy(&hash, &symbol, sizeof(hash));
    unsigned char digest[32];
    bool ok = hash && hash(f, digest);
    fclose(f);
    if (!ok) return DEFER;
    if (json) append(out, "{\"hash\":\"");
    for (unsigned i = 0; i < sizeof(digest); ++i)
        append(out, "%02x", digest[i]);
    if (json) {
        append(out, "\",\"file\":");
        json_path(out, argv[0]);
        append(out, "}");
    }
    append(out, "\n");
    return 0;
}
#endif

static int process_link(int id, int argc, char **argv, bool json, struct output *out) {
    long pid;
    if (argc != 1 || !positive(argv[0], &pid)) return DEFER;
    const char *field = id == 130 ? "cwd" : "exe";
    char path[80], target[PATH_MAX + 1];
    snprintf(path, sizeof(path), "/proc/%ld/%s", pid, field);
    ssize_t n = readlink(path, target, sizeof(target) - 1);
    if (n < 0 || n == (ssize_t)(sizeof(target) - 1)) return DEFER;
    target[n] = 0;
    if (!valid_utf8(target)) return DEFER;
    if (json) {
        append(out, "{\"%s\":", field);
        write_json_string(out, target);
        append(out, "}\n");
    } else
        append(out, "%s\n", target);
    return 0;
}

static bool count_file_lines(FILE *file, uint64_t *lines) {
    char block[131072], last = '\n';
    size_t n;
    *lines = 0;
    while ((n = fread(block, 1, sizeof(block), file))) {
        *lines += block_newlines(block, n);
        last = block[n - 1];
    }
    if (last != '\n') ++*lines;
    return !ferror(file);
}

static int file_line_counts(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (!argc) return DEFER;
    out->capacity = 8192;
    out->json = json;
    if (json) append(out, "{\"files\":[");
    for (int i = 0; i < argc; ++i) {
        if (*argv[i] == '-' || *argv[i] == '~' || !valid_utf8(argv[i])) return DEFER;
        FILE *file = open_regular(argv[i]);
        if (!file) return DEFER;
        uint64_t lines;
        bool ok = count_file_lines(file, &lines);
        fclose(file);
        if (!ok) return DEFER;
        if (json) {
            append(out, "%s{\"path\":", i ? "," : "");
            write_json_string(out, argv[i]);
            append(out, ",\"lines\":%" PRIu64 "}", lines);
        } else {
            append(out, "%s%" PRIu64, i ? " " : "", lines);
        }
    }
    append(out, json ? "]}\n" : "\n");
    return 0;
}

static void file_metadata(struct output *out, bool json, int64_t ns, off_t size, mode_t mode) {
    const char *kind = S_ISREG(mode) ? "file" : S_ISDIR(mode) ? "dir" : S_ISLNK(mode) ? "link" : "other";
    append(out, json ? "{\"mtime_ns\":%" PRId64 ",\"size\":%jd,\"mode\":\"%o\",\"type\":\"%s\""
                     : "%" PRId64 " %jd %o %s",
           ns, (intmax_t)size, (unsigned)mode & 07777, kind);
}

typedef bool (*scan_hash)(FILE *, unsigned char *, uint64_t *);

static bool scan_file(const char *path, bool follow, struct stat *st,
                      scan_hash hash, unsigned char *digest, uint64_t *lines) {
    if (!S_ISREG(st->st_mode)) return false;
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | (follow ? 0 : O_NOFOLLOW));
    if (fd < 0) return false;
    FILE *file = NULL;
    if (!fstat(fd, st) && S_ISREG(st->st_mode)) file = fdopen(fd, "rb");
    if (!file) { close(fd); return false; }
    bool ok = hash ? hash(file, digest, lines) : count_file_lines(file, lines);
    struct stat end;
    ok = ok && !fstat(fd, &end) && end.st_size == st->st_size &&
        end.st_mtim.tv_sec == st->st_mtim.tv_sec && end.st_mtim.tv_nsec == st->st_mtim.tv_nsec &&
        end.st_ctim.tv_sec == st->st_ctim.tv_sec && end.st_ctim.tv_nsec == st->st_ctim.tv_nsec;
    fclose(file);
    return ok;
}

static int file_info(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    bool follow = false, lines = false, digest = false, literal = false;
    int first = 0;
    for (; first < argc && argv[first][0] == '-'; ++first) {
        const char *arg = argv[first];
        if (!strcmp(arg, "--")) { literal = true; ++first; break; }
        if (!strcmp(arg, "--lines")) lines = true;
        else if (!strcmp(arg, "--hash")) digest = true;
        else if (!strcmp(arg, "--follow")) follow = true;
        else if (arg[1] && strspn(arg + 1, "lHL") == strlen(arg + 1)) {
            lines |= strchr(arg, 'l') != NULL;
            digest |= strchr(arg, 'H') != NULL;
            follow |= strchr(arg, 'L') != NULL;
        } else return DEFER;
    }
    if (first >= argc) return DEFER;
    for (int i = first; i < argc; ++i) {
        const char *name = argv[i];
        if ((!literal && *name == '-') || *name == '~' || !*name || !valid_utf8(name) ||
            strlen(name) >= PATH_MAX) return DEFER;
    }
    scan_hash hash = NULL;
    if (digest) {
#ifdef COPS_CRYPTO
        void *symbol = sibling_symbol("hash.so", "cops_sha256_lines");
        _Static_assert(sizeof(hash) == sizeof(symbol), "dlopen function pointer size");
        memcpy(&hash, &symbol, sizeof(hash));
#endif
        if (!hash) return DEFER;
    }
    out->capacity = 8192;
    out->json = json;
    if (json) append(out, "{\"files\":[");
    for (int i = first; i < argc; ++i) {
        /* Match pathlib's lexical cleanup before lstat, including a link
           named with a trailing slash or "/.". Display the original name. */
        char path[PATH_MAX];
        strcpy(path, argv[i]);
        size_t len = strlen(path);
        while (len > 1 && (path[len - 1] == '/' || (path[len - 1] == '.' && path[len - 2] == '/')))
            path[--len] = 0;
        struct stat st;
        if (follow ? stat(path, &st) : lstat(path, &st)) return DEFER;
        uint64_t count = 0;
        unsigned char bytes[32];
        if ((lines || digest) && !scan_file(path, follow, &st, hash, bytes, lines ? &count : NULL))
            return DEFER;
        if (st.st_mtim.tv_sec < INT64_MIN / 1000000000 || st.st_mtim.tv_sec >= INT64_MAX / 1000000000)
            return DEFER;
        int64_t ns = (int64_t)st.st_mtim.tv_sec * 1000000000 + st.st_mtim.tv_nsec;
        if (json && i > first) append(out, ",");
        file_metadata(out, json, ns, st.st_size, st.st_mode);
        if (lines) append(out, json ? ",\"lines\":%" PRIu64 : " %" PRIu64, count);
        if (digest) {
            append(out, json ? ",\"hash\":\"" : " ");
            for (size_t j = 0; j < sizeof(bytes); ++j) append(out, "%02x", bytes[j]);
            if (json) append(out, "\"");
        }
        append(out, json ? ",\"path\":" : " ");
        if (json || !py_printable(argv[i])) write_json_string(out, argv[i]);
        else append(out, "%s", argv[i]);
        append(out, json ? "}" : "\n");
    }
    if (json) append(out, "]}\n");
    return 0;
}
