/* Local source lookups. Stage output before publishing so file/encoding edge cases
   can still take the reference path without partial stdout or diagnostics. */
struct lookup_line {
    char *text;
    size_t capacity;
};

/* pathlib drops empty components and "." but preserves ".." for symlink traversal.
   Whether a path is absolute depends only on its original first character. */
static bool lookup_path(char dest[PATH_MAX], const char *path, size_t length) {
    if (length >= PATH_MAX || (length >= 2 && path[0] == '/' && path[1] == '/')) return false;
    size_t used = 0, i = 0;
    if (length && path[0] == '/') dest[used++] = '/';
    while (i < length) {
        while (i < length && path[i] == '/') ++i;
        size_t first = i;
        while (i < length && path[i] != '/') ++i;
        size_t n = i - first;
        if (!n || (n == 1 && path[first] == '.')) continue;
        if (used && dest[used - 1] != '/') dest[used++] = '/';
        memcpy(dest + used, path + first, n);
        used += n;
    }
    if (!used) dest[used++] = '.';
    dest[used] = 0;
    return valid_utf8(dest);
}

/* These lookups have no offset. Point a full page at a larger limit. */
static void lookup_more(struct output *out, bool more, long limit) {
    if (out->json) append(out, more ? "],\"more\":true}\n" : "]}\n");
    else if (more) append(out, "+ -n %ld\n", 2 * limit);
}

static int lookup_at(const char *source, const char *needle, long context, long limit, bool json,
                     struct output *out) {
    long target = 0;
    size_t path_len = strlen(source);
    if (needle) {
        if (strchr(needle, '\n')) return DEFER;
    } else {
        const char *colon = strrchr(source, ':');
        if (!colon || !positive(colon + 1, &target)) return DEFER;
        path_len = (size_t)(colon - source);
        limit = 1;
    }
    char path[PATH_MAX];
    if (!lookup_path(path, source, path_len) || *path == '~') return DEFER;
    out->capacity = 8192;
    out->json = json;
    if (json) {
        append(out, "{\"file\":");
        json_path(out, path);
        append(out, ",\"lines\":[");
    }
#ifdef COPS_JANSSON
    if (needle && *needle && valid_utf8(needle) && !gzip_path(path)) {
        struct search_options o = {.pattern = needle, .context = context, .limit = limit};
        struct text_window window = {.numbered = true};
        long matches = 0;
        if (!literal_file(&o, path, &matches, &window, out)) return DEFER;
        lookup_more(out, matches > limit, limit);
        return matches ? 0 : 1;
    }
#endif
    FILE *stream = open_log_input(path);
    if (!stream) return DEFER;
    size_t slots = (size_t)context + 1;
    struct lookup_line *ring = calloc(slots, sizeof(*ring));
    int status = DEFER;
    if (!ring) goto done;
    long count = 0, hits = 0, last_hit = 0, emitted = 0;
    bool more = false;
    if (target > context + 1 && !skip_lines(stream, &count, target - context - 1)) goto done;
    while (!out->overflow) {
        struct lookup_line *current = &ring[(size_t)count % slots];
        ssize_t length = getline(&current->text, &current->capacity, stream);
        if (length < 0) {
            if (!feof(stream) || ferror(stream)) goto done;
            break;
        }
        ++count;
        if (length && current->text[length - 1] == '\n') current->text[--length] = 0;
        if (length > 32768 || (size_t)length != strlen(current->text) ||
            !valid_utf8(current->text)) goto done;
        bool found = needle ? strstr(current->text, needle) != NULL : count == target;
        bool match = found && hits < limit;
        more |= found && !match;
        if (match) {
            long start = count - context;
            if (start <= emitted) start = emitted + 1;
            for (long n = start; n < count; ++n) {
                at_row(out, n, ring[(size_t)(n - 1) % slots].text, false, emitted, json);
                emitted = n;
            }
            ++hits;
            last_hit = count;
        }
        if (last_hit && count - last_hit <= context) {
            at_row(out, count, current->text, match, emitted, json);
            emitted = count;
        }
        if ((more || (target && hits)) && count - last_hit >= context) break;
    }
    if (json && target && !hits) append(out, "],\"line_count\":%ld}\n", count);
    else lookup_more(out, more, limit);
    if (target && !hits) {
        if (out->overflow || !py_printable(path)) goto done;
        fprintf(stderr, "%s: %ld lines (requested %ld)\n", path, count, target);
    }
    status = hits ? 0 : 1;
done:
    if (ring)
        for (size_t i = 0; i < slots; ++i)
            free(ring[i].text);
    free(ring);
    fclose(stream);
    return status;
}

/* Match os.path.relpath's lexical .. handling after testing the original path.
   Resolving a symlink before the .. would change the displayed name. */
static char *lookup_relative(const char *cwd, char *path) {
    for (char *p = path; (p = strstr(p, "/.."));) {
        if (p[3] && p[3] != '/') {
            p += 3;
            continue;
        }
        char *prev = p;
        while (prev > path && prev[-1] != '/') --prev;
        if (prev > path) --prev;
        memmove(prev, p + 3, strlen(p + 3) + 1);
        p = prev;
    }
    if (!*path) strcpy(path, "/");
    const char *from = cwd + 1, *to = path + 1;
    while (*from && *to) {
        size_t a = strcspn(from, "/"), b = strcspn(to, "/");
        if (a != b || memcmp(from, to, a)) break;
        from += a;
        to += b;
        if (*from) ++from;
        if (*to) ++to;
    }
    struct output rel = {0};
    while (*from) {
        append(&rel, "../");
        from += strcspn(from, "/");
        if (*from) ++from;
    }
    if (*to)
        append(&rel, "%s", to);
    else if (rel.size && !rel.overflow)
        rel.bytes[--rel.size] = 0;
    else
        append(&rel, ".");
    return rel.overflow ? NULL : strdup(rel.bytes);
}

static int lookup_path_order(const void *a, const void *b) {
    return strcmp(*(char *const *)a, *(char *const *)b);
}

static int where_rows(FILE *stream, const char *root, const char *cwd, bool git, long limit,
                      bool json, struct output *out) {
    char *value = NULL, **paths = NULL;
    size_t bufsize = 0, count = 0, capacity = 0;
    int status = DEFER;
    ssize_t n;
    while ((n = getdelim(&value, &bufsize, '\0', stream)) >= 0) {
        if (!n || value[n - 1] != 0 || !valid_utf8(value)) goto done;
        struct output absolute = {0};
        if (git && *value != '/') append(&absolute, "%s%s", root, !strcmp(root, "/") ? "" : "/");
        append(&absolute, "%s", value);
        if (absolute.overflow || absolute.bytes[0] != '/') goto done;
        struct stat st;
        if (lstat(absolute.bytes, &st) || !(S_ISREG(st.st_mode) || S_ISLNK(st.st_mode))) continue;
        if (count == capacity) {
            if (capacity >= SIZE_MAX / sizeof(*paths) / 2) goto done;
            size_t next = capacity ? capacity * 2 : 16;
            char **p = realloc(paths, next * sizeof(*p));
            if (!p) goto done;
            paths = p;
            capacity = next;
        }
        paths[count] = lookup_relative(cwd, absolute.bytes);
        if (!paths[count]) goto done;
        ++count;
    }
    if (!feof(stream) || ferror(stream)) goto done;
    if (count) qsort(paths, count, sizeof(*paths), lookup_path_order);
    out->json = json;
    if (json) append(out, "{\"paths\":[");
    long shown = 0;
    bool more = false;
    for (size_t i = 0; i < count; ++i) {
        if (i && !strcmp(paths[i - 1], paths[i])) continue;
        if ((more = shown == limit)) break;
        if (json) {
            if (shown) append(out, ",");
            write_json_string(out, paths[i]);
        } else if (py_printable(paths[i])) {
            append(out, "%s\n", paths[i]);
        } else {
            /* Python's isprintable() and ensure_ascii escape Unicode by category. */
            if (!ascii(paths[i]) || strchr(paths[i], 127)) goto done;
            write_json_string(out, paths[i]);
            append(out, "\n");
        }
        ++shown;
    }
    lookup_more(out, more, limit);
    status = shown ? 0 : 1;
done:
    for (size_t i = 0; i < count; ++i) free(paths[i]);
    free(paths);
    free(value);
    return status;
}

static int lookup_where(const char *name, const char *dir, long limit, bool json, struct output *out) {
    char operand[PATH_MAX];
    if (!lookup_path(operand, name, strlen(name))) return DEFER;
    const char *slash = strrchr(operand, '/');
    name = slash ? slash + 1 : operand;
    if (!*name || !strcmp(name, ".") || !strcmp(name, "..")) return DEFER;
    char cwd[PATH_MAX], root[PATH_MAX], arg[PATH_MAX];
    if (!getcwd(cwd, sizeof(cwd)) || !valid_utf8(cwd)) return DEFER;
    if (dir && (!lookup_path(arg, dir, strlen(dir)) || *arg == '~')) return DEFER;
    if (!dir || !strcmp(arg, "."))
        strcpy(root, cwd);
    else {
        int n = snprintf(root, sizeof(root), "%s%s%s", *arg == '/' ? "" : cwd,
                         *arg == '/' || !strcmp(cwd, "/") ? "" : "/", arg);
        if (n < 0 || (size_t)n >= sizeof(root)) return DEFER;
    }
    struct stat st;
    if (stat(root, &st) || !S_ISDIR(st.st_mode)) return DEFER;
    const char *probe[] = {"git", "-C", root, "rev-parse", "--show-toplevel", NULL};
    struct capture result;
    int code = capture_argv(probe, NULL, true, 30000, &result);
    if (code == 124) return capture_timeout(probe, 30);
    if (code) return code;
    bool git = result.status == 0;
    if (!dir && git) {
        ssize_t n = read(result.out_fd, root, sizeof(root));
        if (n < 2 || n == (ssize_t)sizeof(root) || root[n - 1] != '\n') {
            capture_close(&result);
            return DEFER;
        }
        root[n - 1] = 0;
        if (root[0] != '/' || (strcmp(root, "/") && !simple_path(root))) {
            capture_close(&result);
            return DEFER;
        }
    }
    capture_close(&result);
    struct output pattern = {0};
    if (git) append(&pattern, ":(glob)**/");
    for (const char *p = name; *p; ++p)
        append(&pattern, "%s%c", strchr("\\*?[]", *p) ? "\\" : "", *p);
    if (pattern.overflow) return DEFER;
    const char *git_cmd[] = {"git", "-C", root, "ls-files", "-z", "--cached", "--deduplicate",
                             "--others", "--exclude-standard", "--", pattern.bytes, NULL};
    const char *find_cmd[] = {"find", root, "-type", "d", "-name", ".git", "-prune", "-o", "(",
                              "-type", "f", "-o", "-type", "l", ")", "-name", pattern.bytes,
                              "-print0", NULL};
    const char *const *cmd = git ? git_cmd : find_cmd;
    code = capture_argv(cmd, NULL, git, 30000, &result);
    if (code == 124) return capture_timeout(cmd, 30);
    if (code) return code;
    int status = DEFER;
    if (!result.status) {
        FILE *stream = fdopen(result.out_fd, "r");
        if (stream) {
            result.out_fd = -1;
            status = where_rows(stream, root, cwd, git, limit, json, out);
            fclose(stream);
        }
    }
    capture_close(&result);
    return status;
}

static int source_lookup(int id, int argc, char **argv, bool json, struct output *out) {
    const char *args[2] = {0};
    size_t count = 0;
    long limit = id == 18 ? 10 : 3, context = 2;
    for (int i = 0; i < argc; ++i) {
        const char *value = numeric_option(argc, argv, &i, 'n', "--limit");
        if (value) {
            if (!positive(value, &limit)) return DEFER;
        } else if (id == 19 && (value = numeric_option(argc, argv, &i, 'C', "--context"))) {
            if (!context_size(value, &context) || context > 512) return DEFER;
        } else if (!strcmp(argv[i], "--json")) {
            json = true;
        } else {
            if (*argv[i] == '-' || count == COUNT(args)) return DEFER;
            args[count++] = argv[i];
        }
    }
    if (!count) return DEFER;
    return id == 18 ? lookup_where(args[0], args[1], limit, json, out)
                    : lookup_at(args[0], args[1], context, limit, json, out);
}
