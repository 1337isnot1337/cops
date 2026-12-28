static int source_candidates_fd = -1;
#if defined(COPS_CRYPTO) || defined(COPS_JANSSON)
static const struct { const char *ext, *lang; } source_suffixes[] = {SOURCE_SUFFIXES};

static const char *source_language(const char *s) {
    const char *base = strrchr(s, '/');
    base = base ? base + 1 : s;
    while (*base == '.') ++base;
    const char *ext = strrchr(s, '.');
    if (ext && ext > base)
        for (size_t i = 0; i < COUNT(source_suffixes); ++i)
            if (!strcasecmp(ext + 1, source_suffixes[i].ext)) return source_suffixes[i].lang;
    return NULL;
}
#endif

#ifdef COPS_CRYPTO
/* The language parsers own all syntax decisions. A miss discards the
 * entire provisional response, including any earlier files in a group. */
struct symbol_query {
    bool focus, outline, tree, locations, signatures, count, no_overloads, bindings, hidden, scan, partial, git;
    unsigned found;
    char suffix[16][2]; /* empty, "*" for a prefix, or "=" for a module assignment */
    char selectors[1024], filters[1024];
    const char *names[16], *terms[16], *globs[16], **blobs;
    char *paths[512];
    size_t names_count, paths_count, globs_count;
    const char *matches[16], *expand[16];
    size_t match_count, expand_count;
    const char *candidates;
    long skip, limit, refs, per_name;
};

static bool symbol_name(const char *name, bool dollar) {
    for (;;) {
        if (!isalpha((unsigned char)*name) && *name != '_' && !(dollar && *name == '$')) return false;
        while (isalnum((unsigned char)*name) || *name == '_' || (dollar && *name == '$')) ++name;
        if (*name != '.') return !*name;
        ++name;
    }
}

static bool symbol_args(struct symbol_query *q, int argc, char **argv, bool *json) {
    bool all = false, refs = false, paths_done = false;
    size_t filter_bytes = 0, selector_bytes = 0;
    for (int i = 0; i < argc; ++i) {
        const char *s = argv[i];
        if (*s == '-') {
            if (q->paths_count) paths_done = true;
            if (!strcmp(s, "--json")) {
                *json = true;
                continue;
            }
            if (!strcmp(s, "-G") || !strcmp(s, "--git")) {
                q->git = true;
                continue;
            }
            if ((!q->focus && !q->outline) || !s[1]) return false;
            if (!strcmp(s, "--hidden")) {
                q->hidden = true;
                continue;
            }
            /* Normalize long flags and bundles such as -lmFetch or -sr0.
             * -s takes a value in outline but is a switch in focus. */
            const char *flags = s + 1, *arg = NULL;
            if (s[1] == '-') {
                if (!strcmp(s, "--locations")) flags = "l";
                else if (!strcmp(s, "--count")) flags = "c";
                else if (q->outline && !strcmp(s, "--tree")) flags = "t";
                else if (q->focus && !strcmp(s, "--signatures")) flags = "s";
                else if (q->focus && !strcmp(s, "--no-overloads")) flags = "i";
                else if (q->focus && !strcmp(s, "--all-refs")) flags = "a";
                else if ((arg = numeric_option(argc, argv, &i, 0, "--limit"))) flags = "n";
                else if ((arg = numeric_option(argc, argv, &i, 0, "--glob"))) flags = "g";
                else if (q->focus && (arg = numeric_option(argc, argv, &i, 0, "--refs"))) flags = "r";
                else if (q->focus && (arg = numeric_option(argc, argv, &i, 0, "--per-name"))) flags = "p";
                else if (q->outline && (arg = numeric_option(argc, argv, &i, 0, "--expand"))) flags = "x";
                else if (q->outline && (arg = numeric_option(argc, argv, &i, 0, "--skip"))) flags = "s";
                else if (q->outline && (arg = numeric_option(argc, argv, &i, 0, "--match"))) flags = "m";
                else return false;
                if (arg && !*arg) return false;
            }
            for (const char *p = flags; *p; ++p) {
                if (*p == 'G') q->git = true;
                else if (*p == 'l') q->locations = true;
                else if (q->outline && *p == 't') q->tree = true;
                else if (*p == 'c') q->count = true;
                else if (q->focus && *p == 's') q->signatures = true;
                else if (q->focus && *p == 'i') q->no_overloads = true;
                else if (q->focus && *p == 'a') {
                    all = true;
                    q->refs = LONG_MAX;
                } else {
                    if (!arg) {
                        arg = p + 1;
                        if (!*arg) {
                            if (++i == argc) return false;
                            arg = argv[i];
                        }
                    }
                    if (*arg == '-' || *arg == '=') return false;
                    if (*p == 'g') {
                        if (q->globs_count == COUNT(q->globs)) return false;
                        q->globs[q->globs_count++] = arg;
                    } else if (*p == 'n') {
                        if (!positive(arg, &q->limit)) return false;
                    } else if (q->focus && *p == 'p') {
                        if (!positive(arg, &q->per_name)) return false;
                    } else if (q->focus && *p == 'r') {
                        refs = true;
                        if (!context_size(arg, &q->refs)) return false;
                    } else if (q->outline && *p == 's') {
                        if (!context_size(arg, &q->skip)) return false;
                    } else if (q->outline && *p == 'm' && ascii(arg)) {
                        size_t len = strlen(arg) + 1;
                        if (len > sizeof(q->filters) - filter_bytes) return false;
                        char *rest = memcpy(q->filters + filter_bytes, arg, len);
                        filter_bytes += len;
                        while (rest) {
                            char *part = strsep(&rest, ",");
                            if (!*part || q->match_count == COUNT(q->matches)) return false;
                            q->matches[q->match_count++] = part;
                        }
                    } else if (q->outline && *p == 'x') {
                        size_t len = strlen(arg) + 1;
                        if (len > sizeof(q->selectors) - selector_bytes) return false;
                        char *rest = memcpy(q->selectors + selector_bytes, arg, len);
                        selector_bytes += len;
                        while (rest) {
                            char *name = strsep(&rest, ",");
                            if (q->expand_count == COUNT(q->expand) || !symbol_name(name, true)) return false;
                            q->expand[q->expand_count++] = name;
                        }
                    } else return false;
                    break;
                }
            }
        } else if (!q->outline && !q->names_count) {
            if (strlen(s) >= sizeof(q->selectors)) return false;
            char *rest = strcpy(q->selectors, s);
            while (rest) {
                char *name = strsep(&rest, ","), *dot = strrchr(name, '.');
                char *mark = q->focus ? strpbrk(name, "*=") : NULL;
                char suffix = mark ? *mark : 0;
                if (mark) {
                    if (mark[1] || (suffix == '=' && (dot || strchr(name, '$')))) return false;
                    *mark = 0;  /* Use the literal stem for file discovery. */
                }
                if (!symbol_name(name, q->focus) || q->names_count == COUNT(q->names)) return false;
                bool duplicate = false;
                for (size_t j = 0; j < q->names_count; ++j)
                    if (q->suffix[j][0] == suffix && !strcmp(q->names[j], name)) duplicate = true;
                if (duplicate) continue;
                q->bindings |= suffix == '=';
                q->suffix[q->names_count][0] = suffix;
                q->names[q->names_count] = name;
                q->terms[q->names_count++] = dot ? dot + 1 : name;
            }
        } else {
            if (paths_done || q->paths_count == COUNT(q->paths) || !py_printable(s) || !valid_utf8(s)) return false;
            for (size_t j = 0; j < q->paths_count; ++j)
                if (!strcmp(q->paths[j], s)) return false;
            q->paths[q->paths_count++] = argv[i];
        }
    }
    if (q->git && (!q->paths_count || q->hidden || q->globs_count)) return false;
    if (q->focus || q->outline) {
        for (size_t j = 0; j < q->paths_count; ++j) {
            const char *path = q->paths[j];
            if (q->git && strchr(path, ':')) {
                if (!source_language(path)) return false;
                continue;
            }
            struct stat st;
            if (stat(path, &st)) return false;
            if (S_ISDIR(st.st_mode) && !q->git) q->scan = true;
            else if (!S_ISREG(st.st_mode) || !source_language(path)) return false;
        }
    }
    if ((q->focus || q->outline) && !q->paths_count) q->scan = true;
    if (q->count + q->locations + q->signatures + q->tree > 1) return false;
    if (q->outline) {
        if (q->expand_count && (q->count || q->tree)) return false;
        if (q->tree) q->locations = true;
        q->signatures = !q->locations && !q->count;
        return true;
    }
    return q->names_count && (q->paths_count || q->scan) && !(all && refs);
}

static int symbol_path_order(const void *lhs, const void *rhs) {
    return strcmp(*(const char *const *)lhs, *(const char *const *)rhs);
}

/* Use the same ignored-file rules as the source parser. Keep the anonymous
 * capture open on a miss so the Python fallback never walks the tree twice. */
static int symbol_discover(struct symbol_query *q, char *paths, size_t capacity) {
    const char *args[2 * COUNT(q->terms) + 2 * COUNT(q->globs) + COUNT(q->paths) + 20] = {SOURCE_SCAN_ARGS};
    size_t n = 0;
    while (args[n]) ++n;
    args[n++] = q->outline ? "--files" : "--files-with-matches";
    if (!q->outline) args[n++] = "-F";
    for (size_t i = 0; i < q->names_count; ++i) {
        args[n++] = "-e";
        args[n++] = q->terms[i];
    }
    if (q->hidden) args[n++] = "--hidden";
    for (size_t i = 0; i < q->globs_count; ++i) {
        args[n++] = "--glob";
        args[n++] = q->globs[i];
    }
    if (!q->hidden) args[n++] = "-g!.*";
    args[n++] = "--";
    if (!q->paths_count) args[n++] = ".";
    for (size_t i = 0; i < q->paths_count; ++i) args[n++] = q->paths[i];
    struct capture c;
    int rc = capture_argv(args, NULL, false, 30000, &c);
    if (rc) return rc == 124 ? capture_timeout(args, 30) : SOURCE_READ;
    struct stat st;
    if (c.status < 0 || c.status > 1 || fstat(c.err_fd, &st) || st.st_size) {
        capture_close(&c);
        return SOURCE_READ;
    }
    close(c.err_fd);
    source_candidates_fd = c.out_fd;
    if (fstat(c.out_fd, &st) || st.st_size < 0) return SOURCE_READ;
    size_t bytes = (size_t)st.st_size;
    if (bytes > capacity) {
        if (!q->outline) return SOURCE_READ;
        bytes = capacity;
        q->partial = true;
    }
    if (pread(c.out_fd, paths, bytes, 0) != (ssize_t)bytes) return SOURCE_READ;
    if (q->partial) while (bytes && paths[bytes - 1]) --bytes;
    if (bytes && paths[bytes - 1]) return SOURCE_READ;
    /* rg normally returns distinct paths in order. Overlapping roots or
     * unusual sort orders require a duplicate check before using the stream. */
    q->candidates = paths;
    q->paths_count = 0;
    const char *prev = NULL;
    bool ordered = true;
    for (const char *p = paths; p < paths + bytes; p += strlen(p) + 1) {
        if (!source_language(p) || !valid_utf8(p) || !py_printable(p)) return SOURCE_READ;
        if (prev && strcmp(prev, p) >= 0) ordered = false;
        prev = p;
        ++q->paths_count;
    }
    if (!ordered) {
        const char **sorted = malloc(q->paths_count * sizeof(*sorted));
        if (!sorted) return SOURCE_READ;
        size_t i = 0;
        for (const char *p = paths; p < paths + bytes; p += strlen(p) + 1) sorted[i++] = p;
        qsort(sorted, i, sizeof(*sorted), symbol_path_order);
        while (i > 1 && strcmp(sorted[i - 1], sorted[i - 2])) --i;
        free(sorted);
        if (i > 1) return SOURCE_READ;
    }
    return 0;
}

static bool private_source_dir(const char *path) {
    struct stat st;
    return !lstat(path, &st) && S_ISDIR(st.st_mode) && st.st_uid == getuid() && !(st.st_mode & 077);
}

typedef bool (*hash_bytes_fn)(const void *, size_t, unsigned char *);

/* Match cops_index.parser_identity. Resolve each installed grammar once
 * during this command, while hashing the actual bytes of each input. */
struct parser_tag {
    const char *lang;
    size_t len;
    char data[192];
};

static bool parser_identity(struct parser_tag *tag, const char *lang) {
    char *root = sibling_path("grammars");
    if (!root) return false;
    int dir = open(root, O_DIRECTORY | O_RDONLY | O_CLOEXEC);
    free(root);
    if (dir < 0) return false;
    char path[128];
    struct stat core, parser;
    const char *package = !strcmp(lang, "tsx") ? "typescript" : lang;
    snprintf(path, sizeof(path), "tree_sitter_%s/_binding.abi3.so.zst", package);
    int rc = fstatat(dir, path, &parser, 0);
    if (rc && errno == ENOENT) {
        path[strlen(path) - 4] = 0;
        rc = fstatat(dir, path, &parser, 0);
    }
    bool ok = !rc && !fstatat(dir, PARSER_CORE, &core, 0) && S_ISREG(parser.st_mode) && S_ISREG(core.st_mode);
    close(dir);
    if (!ok) return false;
    int len = snprintf(tag->data + 32, sizeof(tag->data) - 32, "%s:%ju:%jd%09ld:%ju:%jd%09ld", lang,
                       (uintmax_t)core.st_ino, (intmax_t)core.st_ctim.tv_sec, core.st_ctim.tv_nsec,
                       (uintmax_t)parser.st_ino, (intmax_t)parser.st_ctim.tv_sec, parser.st_ctim.tv_nsec);
    if (len <= 0 || (size_t)len >= sizeof(tag->data) - 32) return false;
    tag->lang = lang;
    tag->len = 32 + (size_t)len;
    return true;
}

static struct parser_tag *parser_tag_for(const char *lang) {
    static struct parser_tag tags[COUNT(source_suffixes)];
    for (size_t i = 0; i < COUNT(tags); ++i)
        if (!tags[i].lang || !strcmp(tags[i].lang, lang)) return &tags[i];
    return NULL;
}

static bool parser_key(hash_bytes_fn hash, unsigned char key[32], const char *lang) {
    /* Match the two parser identities used for .h in cops_index.location. */
    if (!strcmp(lang, "header")) return parser_key(hash, key, "c") && parser_key(hash, key, "cpp");
    struct parser_tag *tag = parser_tag_for(lang);
    if (!tag || (!tag->lang && !parser_identity(tag, lang))) return false;
    memcpy(tag->data, key, 32);
    return hash(tag->data, tag->len, key);
}

#ifdef COPS_ZLIB
#include <zlib.h>

/* Only large declaration lists pay for the optional decoder. */
static char *span_inflate(const char *src, size_t size, char *rows) {
    static __typeof__(&uncompress2) decode;
    if (!decode) {
        void *lib = dlopen(ZLIB_PATH, RTLD_NOW | RTLD_LOCAL);
        void *fn = lib ? dlsym(lib, "uncompress2") : NULL;
        if (!fn) return NULL;
        _Static_assert(sizeof(fn) == sizeof(decode), "dlopen function pointer size");
        memcpy(&decode, &fn, sizeof(decode));
    }
    uLongf length = SPAN_LIMIT;
    uLong n = size;
    if (decode((Bytef *)rows, &length, (const Bytef *)src, &n) != Z_OK ||
        n != size || (length > SPAN_DETAIL && *rows != '^') || memchr(rows, 0, length)) return NULL;
    rows[length] = 0;
    return rows;
}
#endif

struct span_block {
    char *data;
    size_t len;
};

static size_t span_read(int dir, unsigned id, struct span_block *blocks, char *slot) {
    if (blocks && blocks[id].data) {
        memcpy(slot, blocks[id].data, blocks[id].len);
        return blocks[id].len;
    }
    char name[3];
    snprintf(name, sizeof(name), "%02x", id);
    int fd = openat(dir, name, O_RDONLY | O_NOFOLLOW | O_CLOEXEC | O_NONBLOCK);
    if (fd < 0) return 0;
    struct stat st;
    ssize_t n = -1;
    if (!fstat(fd, &st) && S_ISREG(st.st_mode) && st.st_uid == getuid() && !(st.st_mode & 077) &&
        st.st_size >= 66 && st.st_size <= SPAN_SLOT)
        n = read(fd, slot, SPAN_SLOT);
    close(fd);
    if (n < 66 || n != st.st_size) return 0;
    if (blocks && (blocks[id].data = malloc(n))) {
        memcpy(blocks[id].data, slot, n);
        blocks[id].len = n;
    }
    return n;
}

static char *span_record(hash_bytes_fn hash, const unsigned char key[32], char *slot, size_t n) {
    unsigned char check[32];
    for (char *p = slot; slot + n - p >= 66;) {
        size_t len = (unsigned char)p[0] + 256u * (unsigned char)p[1];
        if (len < 66 || len > (size_t)(slot + n - p)) return NULL;
        if (!memcmp(p + 2, key, 32)) {
            if (!hash(p + 2, len - 34, check) || memcmp(check, p + len - 32, 32)) return NULL;
#ifdef COPS_ZLIB
            if (len > 66 && !p[34]) return span_inflate(p + 35, len - 67, slot + SPAN_SLOT);
#endif
            if (memchr(p + 34, 0, len - 66)) return NULL;
            p[len - 32] = 0;
            return p + 34;
        }
        p += len;
    }
    return NULL;
}

/* Verify the actual source bytes and the integrity of the bounded metadata.
 * Filesystem timestamps, inode reuse and concurrent replacements are irrelevant. */
static char *span_slot(int dir, hash_bytes_fn hash, const char *lang, const char *data, char *slot,
                       struct span_block *blocks, const char *selector) {
    unsigned char key[32];
    size_t size = strlen(data);
    if (!hash(data, size, key)) return NULL;
    if (strcmp(lang, "python") && !parser_key(hash, key, lang)) return NULL;
    size_t n = span_read(dir, key[0], blocks, slot);
    bool bindings = selector && *selector == '=';
    char *rows = bindings ? NULL : span_record(hash, key, slot, n);
    if (!rows && selector && n) {
        /* Keep per-query answers separate from whole documents. */
        unsigned char pair[32 + sizeof(((struct symbol_query *)0)->selectors)], selected[32];
        size_t len = strlen(selector);
        if (len > sizeof(pair) - sizeof(key)) return NULL;
        memcpy(pair, key, sizeof(key));
        memcpy(pair + sizeof(key), selector, len);
        if (!hash(pair, sizeof(key) + len, selected)) return NULL;
        selected[0] = key[0] ^ 128;
        rows = span_record(hash, selected, slot, n);
    }
    if (rows) return *rows == '^' ? NULL : rows;
    if (bindings || size < SPAN_MIN || strcmp(lang, "python")) return NULL;
    n = span_read(dir, key[0] ^ 64, blocks, slot);
    rows = span_record(hash, key, slot, n);
    return rows && *rows == '^' ? rows : NULL;
}

struct declaration {
    long first, last;
    const char *name;
    char *header;
    unsigned order, selected;
};

/* Both declarations use the same per-file line buffer. Keep equal spans. */
static bool nested_body(const struct declaration *outer, const struct declaration *d) {
    return outer && outer->first <= d->first && d->last <= outer->last &&
           (outer->first != d->first || outer->last != d->last);
}

/* Read each verified source slice. A plus joins with a space and a leading
 * exclamation mark selects the parser's canonical single quotes. */
static bool declaration_header(struct output *out, struct declaration *d, char **lines, const char *name) {
    char *p = d->header;
    if (p && !strcmp(p, "v")) {
        append(out, out->json ? ",\"signature\":\"%s =\"" : " %s =\n", d->name);
        return !out->overflow;
    }
    if (!p || !*p || !strchr("tmacf", *p)) return false;
    char kind = *p++;
    bool quotes = *p == '!';
    if (quotes) ++p;
    char text[8193];
    size_t used = 0;
    while (p) {
        char *part = strsep(&p, ",");
        if (*part == '+') {
            if (used == sizeof(text) - 1) return false;
            text[used++] = ' ';
            ++part;
        }
        char *line = strsep(&part, ":"), *offset = strsep(&part, ":");
        long n, first, size;
        if (!offset || !part || !positive(line, &n) || n < d->first || n > d->last ||
            !context_size(offset, &first) || !context_size(part, &size)) return false;
        size_t length = strlen(lines[n]);
        if ((size_t)first > length || (size_t)size > length - first || (size_t)size >= sizeof(text) - used)
            return false;
        char *start = lines[n] + first;
        if ((start[0] & 0xc0) == 0x80 || (start[size] & 0xc0) == 0x80) return false;
        memcpy(text + used, start, (size_t)size);
        used += (size_t)size;
    }
    text[used] = 0;
    if (quotes)
        for (size_t i = 0; i < used; ++i)
            if (text[i] == '"') text[i] = '\'';
    append(out, out->json ? ",\"signature\":\"" : " ");
    if (kind != 't' && kind != 'm')
        append(out, "%s%s", kind == 'c' ? "class " : kind == 'a' ? "async " : "", name);
    if (out->json) {
        write_json_body(out, text);
        append(out, "\"");
    } else append(out, "%s\n", text);
    return !out->overflow;
}

static bool declaration_json(struct output *out, const struct symbol_query *q, const char *path,
                             struct declaration *d, char **lines, bool body) {
    bool details = (q->focus || q->outline) && !q->locations;
    if (details && !d->header) return false;
    append(out, "{\"path\":");
    write_json_string(out, path);
    append(out, ",\"name\":\"%s\"", d->name);
    if (details) {
        const char *kind = *d->header == 'c' ? "class" : *d->header == 't' ? "type" :
                           *d->header == 'v' ? "assignment" : "function";
        append(out, ",\"kind\":\"%s\"", kind);
    }
    append(out, ",\"start\":%ld,\"end\":%ld", d->first, d->last);
    if (details && !declaration_header(out, d, lines, d->name)) return false;
    if (body) {
        append(out, ",\"source\":\"");
        for (long j = d->first; j <= d->last && !out->overflow; ++j) {
            if (j != d->first) append(out, "\\n");
            write_json_body(out, lines[j]);
        }
        append(out, "\"");
    }
    append(out, "}");
    return !out->overflow;
}

static bool outline_match(const struct symbol_query *q, const char *text) {
    for (size_t i = 0; i < q->match_count; ++i)
        if (strcasestr(text, q->matches[i])) return true;
    return !q->match_count;
}

/* Keep every matching selector. Apply per-name limits after sorting by source line. */
static unsigned declaration_match(struct symbol_query *q, const char *name, bool binding) {
    if (q->outline) return outline_match(q, name);
    const char *dot = strrchr(name, '.');
    const char *leaf = dot ? dot + 1 : name;
    size_t len = strlen(name);
    unsigned matches = 0;
    for (size_t i = 0; i < q->names_count; ++i) {
        if (binding != (q->suffix[i][0] == '=')) continue;
        const char *wanted = q->names[i];
        size_t n = strlen(wanted);
        /* A trailing star may extend the last component only. */
        size_t end = q->suffix[i][0] == '*' ? (size_t)(leaf - name) + strlen(q->terms[i]) : len;
        if (end < n || end > len) continue;
        const char *start = name + end - n;
        if ((start == name || start == leaf || (q->focus && start[-1] == '.')) && !memcmp(start, wanted, n))
            matches |= 1u << i;
    }
    return matches;
}

static int declaration_order(const void *lhs, const void *rhs) {
    const struct declaration *a = lhs, *b = rhs;
    if (a->first != b->first) return a->first > b->first ? 1 : -1;
    /* Tree-sitter can report several declarations on the same line. */
    return (a->order > b->order) - (a->order < b->order);
}

static int reference_hit(const struct symbol_query *q, const char *line, bool dollar) {
    for (size_t i = 0; i < q->names_count; ++i) {
        size_t len = strlen(q->terms[i]);
        for (const char *p = line; (p = strstr(p, q->terms[i])); ++p) {
            unsigned char left = p == line ? 0 : (unsigned char)p[-1], right = q->suffix[i][0] == '*' ? 0 : p[len];
            if (left >= 128 || right >= 128) return DEFER;
            if (dollar && (left == '$' || right == '$')) continue;
            if (!isalnum(left) && left != '_' && !isalnum(right) && right != '_') return 1;
        }
    }
    return 0;
}

struct symbol_page {
    struct output references;
    const char *first_ref, *prev_ref, *prev_def;
    long definitions, shown, refs, picked[16];
    unsigned shown_names;
    bool many_defs;
};

/* Match python_text only after all raw offsets have been consumed. Bare
 * CR can change the physical line count, which Git scopes must verify. */
static bool python_newlines(char *data) {
    const char *src = data;
    if (!strncmp(data, "\xef\xbb\xbf", 3)) src += 3;
    else if (!strchr(data, '\r')) return true;
    char *dst = data;
    for (; *src; ++src) {
        if (*src == '\r') {
            if (src[1] != '\n') return false;
        } else *dst++ = *src;
    }
    *dst = 0;
    return true;
}

/* Decode locations against the exact bytes hashed by span_slot. Scope
 * lookups select by line range, so they do not need a name query. */
static bool parse_declarations(struct symbol_query *q, const char *lang, char *data, char *rows,
                               struct declaration *spans, size_t *size, long *nlines) {
    if (!valid_utf8(data)) return false;
    bool python = !strcmp(lang, "python");
    /* Keep encoding cookies with tokenize. */
    const char *head = python ? data : NULL;
    for (int i = 0; i < 2 && head; ++i) {
        size_t n = strcspn(head, "\n");
        if (memmem(head, n, "coding:", 7) || memmem(head, n, "coding=", 7)) return false;
        head = head[n] ? head + n + 1 : NULL;
    }
    size_t bytes = strlen(data), cursor = 0;
    long count = block_newlines(data, bytes) + 1;
    if (count > 131072) return false;
    bool compact = rows && *rows == '^';
    if (compact) ++rows;
    long previous = 0;
    size_t total = 0;
    while (rows && *rows) {
        char *name = strsep(&rows, "\n"), *start = strsep(&name, " ");
        if (!name || total == SPAN_ROWS) return false;
        char *length = strsep(&name, " ");
        struct declaration *d = &spans[total++];
        char *spelling = strsep(&name, " ");
        d->name = spelling;
        d->header = name;
        d->order = (unsigned)total;
        long span;
        if (!d->name || !positive(start, &d->first) || !positive(length, &span)) return false;
        if (compact) {
            if (d->first > count - previous + 1) return false;
            previous = d->first = previous + (d->first - 1);
            char *at = strchr(spelling, '@');
            if (at) {
                size_t width = strlen(at);
                long gap;
                if (width < 5 || width > 64 || !positive(at + 1, &gap) || (size_t)(gap - 1) > bytes - cursor)
                    return false;
                cursor += (size_t)(gap - 1);
                if (width > bytes - cursor) return false;
                memcpy(at, data + cursor, width);
                cursor += width;
            }
        }
        if (!symbol_name(d->name, !q || q->focus || q->outline) ||
            d->first < 1 || d->first > count || span > count - d->first + 1) return false;
        d->last = d->first + span - 1;
        d->selected = q ? declaration_match(q, d->name, d->header && !strcmp(d->header, "v")) : 0;
        /* Only references and line-to-scope lookups need nonmatching names. */
        if (q && !q->refs && !d->selected) --total;
    }
    if (python && !python_newlines(data)) return false;
    qsort(spans, total, sizeof(*spans), declaration_order);
    *size = total;
    *nlines = count;
    return true;
}

static bool python_overload(char **lines, const struct declaration *d) {
    for (long i = d->first; i <= d->last; ++i) {
        const char *p = lines[i] + strspn(lines[i], " \t\f");
        if (!*p || *p == '#') continue;
        if (*p++ != '@') break;
        p += strspn(p, " \t\f");
        size_t n = strcspn(p, "#");
        while (n && strchr(" \t\f", p[n - 1])) --n;
        if (n >= 8 && (n == 8 || p[n - 9] == '.') && !memcmp(p + n - 8, "overload", 8)) return true;
    }
    return false;
}

/* NULL continues a scope after a gap. An empty name ends a module-level group. */
static void reference_run(struct output *out, long first, long last, const char *scope) {
    append(out, "%ld", first);
    if (last > first) append(out, last == first + 1 ? ",%ld" : "-%ld", last);
    if (scope) append(out, "%s%s\n", *scope ? " " : "", scope);
    else append(out, ",");
}

static bool symbol_file(struct symbol_query *q, const char *lang, const char *path, char *data, char *rows,
                        struct symbol_page *page, struct output *out) {
    struct declaration spans[SPAN_ROWS];
    size_t total;
    long count;
    if (!parse_declarations(q, lang, data, rows, spans, &total, &count)) return false;
    if (!total && !q->refs) return true;
    bool skip_overloads = q->no_overloads && !strcmp(lang, "python");
    char **lines = NULL;
    if (skip_overloads || q->expand_count || (!q->locations && !q->count)) {
        lines = malloc((count + 1) * sizeof(*lines));
        if (!lines) return false;
        for (long i = 1; i <= count; ++i) lines[i] = strsep(&data, "\n");
    }
    bool single = !q->scan && q->paths_count == 1;
    const char *label = (q->focus || q->outline) && !strncmp(path, "./", 2) ? path + 2 : path;
    const struct declaration *shown = NULL, *owner = NULL;
    /* The reference pass below reuses this stack after the outline. */
    struct declaration *active[COUNT(spans)];
    size_t indent = 0;
    for (size_t i = 0; i < total && !out->overflow; ++i) {
        struct declaration *d = &spans[i];
        if (!d->selected || (skip_overloads && python_overload(lines, d))) continue;
        q->found |= d->selected;
        if (++page->definitions <= q->skip || q->count || page->shown >= q->limit) continue;
        if (q->per_name) {
            bool take = false;
            for (size_t k = 0; k < q->names_count; ++k) {
                if ((d->selected & (1u << k)) && page->picked[k] < q->per_name) {
                    ++page->picked[k];
                    take = true;
                }
            }
            if (!take) continue;
        }
        ++page->shown;
        page->shown_names |= d->selected;
        bool body = !q->locations && !q->signatures;
        for (size_t k = 0; k < q->expand_count && !body; ++k) {
            size_t n = strlen(d->name), m = strlen(q->expand[k]);
            body = n >= m && (n == m || d->name[n - m - 1] == '.') && !strcmp(d->name + (n - m), q->expand[k]);
        }
        if (out->json) {
            if (page->shown > 1) append(out, ",");
            if (!declaration_json(out, q, path, d, lines, body)) {
                free(lines);
                return false;
            }
            continue;
        }
        if (!single && path != page->prev_def) {
            if (page->prev_def) page->many_defs = true;
            append(out, q->tree ? "%s:\n" : q->focus || q->outline ? "%s\n" : "%s:", label);
        }
        page->prev_def = path;
        if (q->tree) {
            const char *name = d->name;
            while (indent) {
                const struct declaration *parent = active[indent - 1];
                size_t len = strlen(parent->name);
                if (nested_body(parent, d) && !strncmp(parent->name, name, len) && name[len] == '.') {
                    name += len + 1;
                    break;
                }
                --indent;
            }
            append(out, "%*s%s\n", (int)indent * 2, "", name);
            active[indent++] = d;
            continue;
        }
        append(out, "%ld", d->first);
        if (d->last != d->first) append(out, "-%ld", d->last);
        if (q->signatures && !body) {
            const char *name = d->name;
            if (q->outline && d->header && *d->header == 'c' && !strchr(name, '.')) owner = d;
            else if (nested_body(owner, d)) {
                size_t len = strlen(owner->name);
                if (!strncmp(name, owner->name, len) && name[len] == '.') name += len;
            }
            if (!declaration_header(out, d, lines, name)) {
                free(lines);
                return false;
            }
            continue;
        }
        if (!body || ((q->focus || q->outline) && strchr(d->name, '.'))) append(out, " %s", d->name);
        if (body && (q->focus || q->outline) && nested_body(shown, d)) {
            append(out, " [above]\n");
            continue;
        }
        append(out, "\n");
        if (!body) continue;
        for (long j = d->first; j <= d->last && !out->overflow; ++j) append(out, "%s\n", lines[j]);
        shown = d;
    }
    bool ok = !out->overflow;
    bool dollar = !strcmp(lang, "javascript") || !strcmp(lang, "typescript") ||
                  !strcmp(lang, "tsx") || !strcmp(lang, "java");
    const char *group = NULL, *caller = NULL;
    long first = 0, last = 0;
    /* Enter each declaration at most once. Only materialize the scopes of
     * visible references, counting later hits outside all selected bodies. */
    size_t depth = 0, index = 0;
    long excluded = 0;
    for (long n = 1; ok && q->refs && n <= count; ++n) {
        char *line = lines ? lines[n] : strsep(&data, "\n");
        if (n <= excluded) continue;
        int hit = reference_hit(q, line, dollar);
        if (!hit) continue;
        if (hit == DEFER) {
            ok = false;
            break;
        }
        while (index < total && spans[index].first <= n) {
            struct declaration *d = &spans[index++];
            if (d->selected) {
                if (d->last > excluded) excluded = d->last;
            } else if (!q->count && page->refs < q->refs && d->last >= n) active[depth++] = d;
        }
        if (n <= excluded || ++page->refs > q->refs || q->count) continue;
        while (depth && active[depth - 1]->last < n) --depth;
        const char *scope = depth ? active[depth - 1]->name : NULL;
        if (out->json) {
            struct output *refs = &page->references;
            append(refs, "%s{\"path\":", refs->size ? "," : "");
            write_json_string(refs, path);
            append(refs, ",\"line\":%ld,\"scope\":", n);
            if (scope) write_json_string(refs, scope);
            else append(refs, "null");
            if (!q->locations) {
                append(refs, ",\"text\":");
                write_json_string(refs, line);
            }
            append(refs, "}");
            ok = !refs->overflow;
            continue;
        }
        if (!page->first_ref) page->first_ref = path;
        if (!single && page->prev_ref && page->prev_ref != path) append(&page->references, "%s\n", label);
        page->prev_ref = path;
        if (q->locations) {
            if (!scope) scope = "";
            bool same = group && !strcmp(scope, group);
            if (!same || n != last + 1) {
                if (group) reference_run(&page->references, first, last, same ? NULL : group);
                group = scope;
                first = n;
            }
            last = n;
            ok = !page->references.overflow;
            continue;
        }
        while (isspace((unsigned char)*line) || (*line >= 28 && *line <= 31)) ++line;
        size_t len = strlen(line);
        while (len && (isspace((unsigned char)line[len - 1]) || (line[len - 1] >= 28 && line[len - 1] <= 31)))
            line[--len] = 0;
        if (!len || (unsigned char)*line >= 128 || (unsigned char)line[len - 1] >= 128) ok = false;
        if (caller && scope && !strcmp(caller, scope))
            append(&page->references, " %ld: %s\n", n, line);
        else
            append(&page->references, "%ld%s%s: %s\n", n, scope ? " " : "", scope ? scope : "", line);
        caller = scope;
        if (page->references.overflow) ok = false;
    }
    if (group) reference_run(&page->references, first, last, group);
    free(lines);
    return ok && !page->references.overflow;
}

static const char *source_root(void) {
    const char *root = getenv("XDG_RUNTIME_DIR"), *enabled = getenv("COPS_SOURCE_CACHE");
    if (!root || *root != '/' || (enabled && !strcmp(enabled, "0")) ||
        getenv("PYTHONWARNINGS") || getenv("PYTHONINTMAXSTRDIGITS"))
        return NULL;
    return root;
}

static int source_index_open(const char *root, hash_bytes_fn *hash) {
    if (!root) return -1;
    char folder[PATH_MAX];
    int n = snprintf(folder, sizeof(folder), "%s/%s", root, SPAN_DIRECTORY);
    if (n < 0 || n >= PATH_MAX || !private_source_dir(root) || !private_source_dir(folder)) return -1;
    void *fn = sibling_symbol("hash.so", "cops_hash_bytes");
    if (!fn) return -1;
    _Static_assert(sizeof(*hash) == sizeof(fn), "dlopen function pointer size");
    memcpy(hash, &fn, sizeof(fn));
    return open(folder, O_DIRECTORY | O_NOFOLLOW | O_RDONLY | O_CLOEXEC);
}

/* Reuse normal spans when no assignment name can occur. Python normalizes
 * non-ASCII identifiers before comparing names. */
static bool assignment_index(const struct symbol_query *q, const char *data) {
    if (!ascii(data)) return true;
    for (size_t i = 0; i < q->names_count; ++i)
        if (q->suffix[i][0] == '=' && strstr(data, q->terms[i])) return true;
    return false;
}

static bool indexed_files(const char *root, struct symbol_query *q, struct symbol_page *page, struct output *out) {
    char slot[SPAN_SLOT + SPAN_LIMIT + 1];
    hash_bytes_fn hash;
    int dir = source_index_open(root, &hash);
    if (dir < 0) return false;
    bool ok = true;
    const char *next = q->candidates;
    /* Match cops_index.symbol_location. Reference labels and line windows
     * always need the entire index. Native match strings are ASCII. */
    const char *selector = NULL;
    char query[sizeof(q->selectors) + 1];
    /* A cached subset for one term cannot answer a union of terms. */
    const char *match = q->match_count == 1 ? q->matches[0] : NULL;
    if (match && strlen(match) < sizeof(q->selectors)) {
        query[0] = '?';
        size_t j = 0;
        for (; match[j]; ++j) query[j + 1] = (char)tolower((unsigned char)match[j]);
        query[j + 1] = 0;
        selector = query;
    } else if (!q->refs && q->names_count == 1 && !q->suffix[0][0]) {
        selector = q->names[0];
        if (q->focus) {
            query[0] = ':';
            strcpy(query + 1, selector);
            selector = query;
        }
    }
    bool sparse = q->match_count != 0;
    for (size_t i = 0; i < q->match_count; ++i)
        if (strchr(q->matches[i], '.')) sparse = false;
    /* Large directory scans reuse buckets. Parsing mutates the scratch copy only. */
    struct span_block *blocks = q->paths_count > 256 ? calloc(256, sizeof(*blocks)) : NULL;
    for (size_t i = 0; ok && i < q->paths_count; ++i) {
        const char *path = next ? next : q->paths[i];
        if (next) next += strlen(next) + 1;
        const char *lang = (q->focus || q->outline) ? source_language(path) : "python";
        char *data = q->blobs && q->blobs[i] ? strdup(q->blobs[i]) : small_text(path, 4 * 1024 * 1024);
        /* A previous validated entry confirmed this grammar. No parsed
         * names can contain an absent literal. Match the parser's ASCII
         * restriction and always keep Python syntax diagnostics. */
        if (sparse && data && lang && strcmp(lang, "python")) {
            struct parser_tag *tag = parser_tag_for(lang);
            if (tag && tag->lang && ascii(data) && !outline_match(q, data)) {
                free(data);
                continue;
            }
        }
        const char *key = selector;
        if (q->bindings && data && lang && !strcmp(lang, "python") && assignment_index(q, data)) key = "=";
        char *rows = data && lang ? span_slot(dir, hash, lang, data, slot, blocks, key) : NULL;
        ok = rows && symbol_file(q, lang, path, data, rows, page, out);
        free(data);
        if (q->outline && !q->count && page->definitions - q->skip > q->limit) break;
    }
    if (blocks) {
        for (size_t i = 0; i < 256; ++i) free(blocks[i].data);
        free(blocks);
    }
    close(dir);
    return ok;
}

static void omitted_names(struct output *out, const struct symbol_query *q, const struct symbol_page *page) {
    unsigned omitted = q->found & ~page->shown_names;
    if (!q->focus || q->count || !omitted) return;
    append(out, out->json ? ",\"omitted_names\":[" : "omitted: ");
    const char *sep = "";
    for (size_t i = 0; i < q->names_count; ++i) {
        if (!(omitted & (1u << i))) continue;
        append(out, out->json ? "%s\"%s%s\"" : "%s%s%s", sep, q->names[i], q->suffix[i]);
        sep = ",";
    }
    append(out, out->json ? "]" : "\n");
}

static int finish_symbol_json(struct output *out, const struct symbol_query *q, struct symbol_page *page) {
    if (q->count) {
        append(out, "%ld", page->definitions);
        if (q->focus && q->refs) append(out, ",\"references\":%ld", page->refs);
    } else if (q->focus) {
        struct output *refs = &page->references;
        append(out, "],\"references\":[%s]", refs->large ? refs->large : refs->bytes);
        if (page->definitions > page->shown)
            append(out, ",\"more_definitions\":%ld", page->definitions - page->shown);
        if (page->refs > q->refs) append(out, ",\"more_references\":%ld", page->refs - q->refs);
    } else {
        append(out, "]");
        if (q->outline && page->definitions - q->skip > q->limit)
            append(out, ",\"next\":%ld", q->skip + q->limit);
    }
    omitted_names(out, q, page);
    bool missing = false;
    for (size_t i = 0; i < q->names_count; ++i) {
        if (q->found & (1u << i)) continue;
        append(out, "%s\"%s%s\"", missing ? "," : ",\"missing\":[", q->names[i], q->suffix[i]);
        missing = true;
    }
    append(out, "%s}\n", missing ? "]" : "");
    return !missing && page->definitions > (q->count ? 0 : q->skip) ? 0 : 1;
}

static int symbol_result(const char *root, int id, struct symbol_query *q, bool json, struct output *out) {
    struct symbol_page page = {0};
    /* A single implementation can exceed the preview. Use the normal recovery file. */
    if (q->focus && !q->refs && !out->batched) out->capacity = 8192;
    if (json) {
        out->json = true;
        out->capacity = page.references.capacity = 8192;
        append(out, "{\"%s\":%s", q->outline ? "symbols" : "definitions", q->count ? "" : "[");
    }
    bool ok = !q->paths_count || indexed_files(root, q, &page, out);
    /* A partial list suffices only if the extra row proves there is a next page. */
    if (q->partial && (q->count || page.definitions - q->skip <= q->limit)) ok = false;
    if (json) {
        int rc = ok ? finish_symbol_json(out, q, &page) : SOURCE_READ;
        free(page.references.large);
        if (rc == SOURCE_READ || out->overflow) {
            free(out->large);
            return SOURCE_READ;
        }
        if (source_candidates_fd >= 0) close(source_candidates_fd);
        return rc;
    }
    if (!ok) {
        free(out->large);
        return SOURCE_READ;
    }
    if (id == 27 && out->size > 4600) return SOURCE_READ;
    if (q->count) {
        append(out, "%ld", page.definitions);
        if (q->focus) {
            append(out, " definition%s", page.definitions == 1 ? "" : "s");
            if (q->refs) append(out, ", %ld reference%s", page.refs, page.refs == 1 ? "" : "s");
        }
        append(out, "\n");
    } else if (page.refs) {
        append(out, "refs\n");
        if ((q->scan || q->paths_count > 1) && (page.many_defs || page.first_ref != page.prev_def)) {
            const char *p = page.first_ref;
            append(out, "%s\n", !strncmp(p, "./", 2) ? p + 2 : p);
        }
        append(out, "%s", page.references.bytes);
    }
    if (!q->count && q->outline && page.definitions - q->skip > q->limit)
        append(out, "+ -s %ld\n", q->skip + q->limit);
    else if (!q->count && q->focus && page.definitions > page.shown)
        append(out, "+%ld definitions\n", page.definitions - page.shown);
    if (!q->count && page.refs > q->refs) append(out, "+%ld references\n", page.refs - q->refs);
    omitted_names(out, q, &page);
    bool missing = false;
    for (size_t i = 0; i < q->names_count; ++i) {
        if (q->found & (1u << i)) continue;
        if (!q->focus && page.definitions) return SOURCE_READ;  /* 27 reports partial matches on stderr. */
        if (q->focus) append(out, "%s%s%s", missing ? "," : "missing: ", q->names[i], q->suffix[i]);
        missing = true;
    }
    if (missing && q->focus) append(out, "\n");
    if (out->overflow) {
        free(out->large);
        return SOURCE_READ;
    }
    if (source_candidates_fd >= 0) close(source_candidates_fd);
    return !missing && page.definitions > (q->count ? 0 : q->skip) ? 0 : 1;
}

#ifdef COPS_JANSSON
static int git_symbols(const char *root, int id, struct symbol_query *q, bool json, struct output *out);
#endif

static int cached_symbols(int id, int argc, char **argv, bool json, struct output *out) {
    const char *root = source_root();
    if (!root) return SOURCE_READ;
    struct symbol_query q = {.focus = id == 29, .outline = id == 28,
                             .limit = id == 29 ? FOCUS_LIMIT : id == 28 ? OUTLINE_LIMIT : LONG_MAX,
                             .refs = id == 29 ? REF_LIMIT : 0};
    if (!symbol_args(&q, argc, argv, &json)) return SOURCE_READ;
    /* A batch must be safe to replay. Only consult existing local indexes. */
    if (out->batched && (q.scan || q.git || json)) return DEFER;
    char candidates[256 * 1024];
    if (q.scan) {
        int rc = symbol_discover(&q, candidates, sizeof(candidates));
        if (rc) return rc;
    }
    if (q.git) {
#ifdef COPS_JANSSON
        return git_symbols(root, id, &q, json, out);
#else
        return SOURCE_READ;
#endif
    }
    return symbol_result(root, id, &q, json, out);
}
#endif
