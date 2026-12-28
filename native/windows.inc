#ifdef COPS_JANSSON
/* File order follows the request. Within each file, expand the context
 * first, then consume the union once in source order. */
struct window_file {
    char *path, *blob;
    size_t count, length;
    long tail, last_start;
    uint64_t gaps;
    struct range spans[64];
};

enum window_scope { NO_SCOPE, SCOPE_BODY, SCOPE_LOCATION };

#ifdef COPS_CRYPTO
static void scope_hits(struct output *out, const struct window_file *file, uint64_t hits) {
    struct hit_run run = {0};
    for (size_t i = 0; hits; ++i, hits >>= 1) {
        if (!(hits & 1)) continue;
        if (out->json) append(out, "%ld%s", file->spans[i].first, hits == 1 ? "" : ",");
        else hit_number(out, &run, file->spans[i].first);
    }
    if (!out->json) hit_number(out, &run, 0);
}

static void emit_scope(struct output *out, struct text_window *w, const struct declaration *d, char **lines,
                       const struct window_file *file, uint64_t hits, bool above) {
    if (out->json) {
        append(out, "%s{\"path\":", w->emitted ? "," : "");
        write_json_string(out, w->path);
        append(out, ",\"first\":%ld,\"last\":%ld,\"name\":", d->first, d->last);
        if (d->name) write_json_string(out, d->name);
        else append(out, "null");
        if (hits) {
            append(out, ",\"matches\":[");
            scope_hits(out, file, hits);
            append(out, "]");
        }
        if (lines) {
            append(out, ",\"lines\":[");
            for (long n = d->first; n <= d->last && !out->overflow; ++n) {
                if (n != d->first) append(out, ",");
                write_json_string(out, lines[n]);
            }
            append(out, "]");
        }
        append(out, "}");
    } else {
        append(out, "%s%ld", lines ? "@@" : "", d->first);
        if (lines || d->last != d->first) append(out, "-%ld", d->last);
        if (hits && d->first != d->last) {
            append(out, ":");
            scope_hits(out, file, hits);
        }
        append(out, " %s%s\n", d->name ? d->name : "<module>", above ? " [above]" : "");
        if (lines && !above)
            for (long n = d->first; n <= d->last && !out->overflow; ++n) append(out, "%s\n", lines[n]);
    }
    w->emitted = true;
}

static bool read_scopes(int dir, hash_bytes_fn hash, struct window_file *file, bool body, bool mark,
                        struct text_window *w, struct output *out) {
    const char *lang = source_language(file->path);
    if (!lang) return false;
    char *data = file->blob ? strdup(file->blob) : small_text(file->path, 4 * 1024 * 1024);
    if (!data) return false;
    qsort(file->spans, file->count, sizeof(*file->spans), range_order);
    char slot[SPAN_SLOT + SPAN_LIMIT + 1], selector[sizeof(((struct symbol_query *)0)->selectors)];
    size_t at = 0;
    for (size_t i = 0; i < file->count; ++i) {
        int n = snprintf(selector + at, sizeof(selector) - at, "%c%ld-%ld", i ? ',' : '@',
                         file->spans[i].first, file->spans[i].last);
        if (n < 0 || (size_t)n >= sizeof(selector) - at) {
            at = 0;
            break;
        }
        at += (size_t)n;
    }
    char *rows = span_slot(dir, hash, lang, data, slot, NULL, at ? selector : NULL);
    struct declaration spans[SPAN_ROWS], seen[COUNT(file->spans)];
    size_t total, used = 0;
    long count;
    bool ok = false;
    char **lines = NULL;
    if (!rows || !parse_declarations(NULL, lang, data, rows, spans, &total, &count)) goto done;
    size_t size = strlen(data);
    if (!size || data[size - 1] == '\n') --count;
    if (body) {
        lines = malloc((count + 1) * sizeof(*lines));
        if (!lines) goto done;
        char *next = data;
        for (long i = 1; i <= count; ++i) lines[i] = strsep(&next, "\n");
    }
    /* A hit may return to an outer declaration after a nested one. */
    _Static_assert(COUNT(file->spans) <= 64, "scope hit mask");
    uint64_t hits[COUNT(file->spans)] = {0};
    for (size_t i = 0; i < file->count && !out->overflow; ++i) {
        struct range r = file->spans[i];
        if (r.last > count) goto done;
        struct declaration best = {.first = r.first, .last = r.last};
        for (size_t j = 0; j < total && spans[j].first <= r.first; ++j) {
            const struct declaration *d = &spans[j];
            if (d->last > count) goto done;
            if (d->last >= r.last && (!best.name || d->last - d->first <= best.last - best.first))
                best = *d;
        }
        size_t k = 0;
        while (k < used && (seen[k].first != best.first || seen[k].last != best.last ||
                            seen[k].name != best.name)) ++k;
        if (k == used) seen[used++] = best;
        if (mark) hits[k] |= UINT64_C(1) << i;
    }
    const struct declaration *shown = NULL;
    for (size_t k = 0; k < used && !out->overflow; ++k) {
        bool above = lines && !out->json && nested_body(shown, &seen[k]);
        emit_scope(out, w, &seen[k], lines, file, hits[k], above);
        if (!above) shown = &seen[k];
    }
    ok = !out->overflow;
done:
    free(lines);
    free(data);
    return ok;
}

static bool indexed_scope_hits(const struct search_options *o, const struct output *raw, bool single,
                               struct output *out) {
    hash_bytes_fn hash;
    int dir = source_index_open(source_root(), &hash);
    if (dir < 0) return false;
    bool ok = false;
    struct text_window w = {0};
    json_auto_t *seen = o->paths_count > 1 ? json_object() : NULL;
    const char *p = output_text(raw), *end = p + raw->size;
    while (p < end) {
        const char *path = p;
        p += strlen(path) + 1;
        struct window_file file = {.path = (char *)path};
        if (p >= end || !py_printable(path)) goto done;
        /* Overlapping roots may return the same file in separate groups.
         * Have the parser merge them before rendering declarations. */
        if (o->paths_count > 1 && (!seen || json_object_get(seen, path) ||
                                   json_object_set(seen, path, json_true()))) goto done;
        for (;;) {
            char *tail;
            long line = strtol(p, &tail, 10);
            if (file.count == COUNT(file.spans) || line < 1 || line == LONG_MAX) goto done;
            file.spans[file.count++] = (struct range){line, line};
            p = tail + 1;
            if (!*tail) break;
            if (*tail != ',') goto done;
        }
        const char *label = !out->json && !strncmp(path, "./", 2) ? path + 2 : path;
        if (!text_path(&w, out, label, single) || !read_scopes(dir, hash, &file, !o->locations, true, &w, out))
            goto done;
    }
    ok = true;
done:
    close(dir);
    return ok;
}
#endif

/* Search exactly once. The same page of locations feeds the indexed
 * reader or, on a cache miss, the language parser. */
static int search_scopes(const struct search_options *o, struct output *out) {
    long count = 0;
    struct search_options hits = *o;
    hits.json = hits.locations = true;
    hits.scope_total = &count;
    OUTPUT_BUFFER(raw);
    int rc = search_matches(&hits, &raw);
    if (rc != 0 && rc != 1) return rc;
    if (raw.overflow) return DEFER;
    struct stat st;
    bool single = o->paths_count == 1 && !stat(o->paths[0], &st) && S_ISREG(st.st_mode);
    out->capacity = 8192;
    out->json = o->json;
    if (out->json) append(out, "{\"blocks\":[");
    bool ready = !raw.size;
#ifdef COPS_CRYPTO
    if (!ready) ready = indexed_scope_hits(o, &raw, single, out);
#endif
    if (ready) {
        struct search_options render = *o;
        render.locations = false;
        return text_finish(&render, out, count);
    }
    release_output(out);
    *out = (struct output){0};
    char header[96];
    int n = snprintf(header, sizeof(header), "%d %d %d %ld %ld %d %ld", o->json, o->locations, single,
                     o->skip, o->limit, o->counted, count);
    if (n < 0 || (size_t)n >= sizeof(header)) return DEFER;
    int fd = capture_file();
    if (fd < 0) return DEFER;
    if (write(fd, header, n + 1) != n + 1 || write(fd, output_text(&raw), raw.size) != (ssize_t)raw.size ||
        lseek(fd, 0, SEEK_SET) < 0) {
        close(fd);
        return DEFER;
    }
    source_candidates_fd = fd;
    return SOURCE_READ;
}

/* Keep only the requested lines. Consume the rest of each earlier blob
 * to reach the next header, but close the last pipe as soon as possible. */
static bool window_slices(FILE *stream, struct window_file *file, size_t left,
                          size_t *budget, bool last, bool *cut) {
    OUTPUT_BUFFER(selected);
    char buf[65536];
    size_t i = 0;
    long line = 1;
    while (left && (!last || i < file->count)) {
        size_t n = left < sizeof(buf) ? left : sizeof(buf);
        if (fread(buf, 1, n, stream) != n) return false;
        left -= n;
        size_t pos = 0;
        while (pos < n && i < file->count) {
            struct range r = file->spans[i];
            bool keep = line >= r.first;
            uint64_t breaks, want = keep ? r.last - line + 1 : r.first - line;
            size_t used = line_span(buf + pos, n - pos, want, &breaks);
            if (keep) {
                if (used > *budget) return false;
                *budget -= used;
                append_bytes(&selected, buf + pos, used);
                if (selected.overflow) return false;
            }
            pos += used;
            line += (long)breaks;
            if (line > r.last) ++i;
        }
    }
    *cut = left != 0;
    if (!*cut && getc(stream) != 0) return false;
    if (!selected.size) return false;
    file->length = selected.size;
    if (selected.large) {
        file->blob = selected.large;
        selected.large = NULL;
    } else {
        file->blob = malloc(selected.size + 1);
        if (!file->blob) return false;
        memcpy(file->blob, selected.bytes, selected.size + 1);
    }
    return true;
}

/* NUL framing keeps filenames and unterminated blobs independent. Scope
 * and suffix queries use whole blobs under the same size limits. */
static bool window_blob(FILE *stream, struct window_file *file, size_t *budget,
                        bool scope, bool last, bool *cut) {
    char header[96];
    size_t n = 0;
    int c;
    while ((c = getc(stream))) {
        if (c == EOF || n + 1 >= sizeof(header)) return false;
        header[n++] = (char)c;
    }
    header[n] = 0;
    size_t oid = strspn(header, "0123456789abcdef");
    if ((oid != 40 && oid != 64) || strncmp(header + oid, " blob ", 6)) return false;
    char *end, *size = header + oid + 6;
    errno = 0;
    unsigned long bytes = strtoul(size, &end, 10);
    if (end == size || *end || *size == '-' || errno == ERANGE) return false;
    if (!scope && !file->tail) return window_slices(stream, file, bytes, budget, last, cut);
    if (bytes > 4 * 1024 * 1024 || bytes > *budget) return false;
    file->length = bytes;
    *budget -= bytes;
    file->blob = malloc(bytes + 1);
    return file->blob && fread(file->blob, 1, bytes + 1, stream) == bytes + 1 && !file->blob[bytes];
}

static int window_blobs(struct window_file *files, size_t count, bool scope) {
    int input = capture_file(), ends[2];
    if (input < 0) return DEFER;
    size_t remaining = 0;
    for (size_t i = 0; i < count; ++i) {
        const char *path = files[i].path;
        if (!strchr(path, ':')) continue;
        ++remaining;
        if (!capture_block(input, path, strlen(path) + 1)) {
            close(input);
            return DEFER;
        }
    }
    if (!remaining || lseek(input, 0, SEEK_SET) || !capture_pipe(ends)) {
        close(input);
        return remaining ? DEFER : 0;
    }
    const char *cmd[] = {"git", "cat-file", "--batch", "-Z", NULL};
    int null = open("/dev/null", O_WRONLY | O_CLOEXEC);
    pid_t child = null < 0 ? -1 : capture_launch(cmd, NULL, true, input, ends[1], null, NULL);
    if (null >= 0) close(null);
    close(input);
    close(ends[1]);
    if (child < 0) {
        close(ends[0]);
        return DEFER;
    }
    struct capture_reader reader = {.fd = ends[0], .deadline = clock_ms() + 30000};
    FILE *stream = fopencookie(&reader, "r", (cookie_io_functions_t){.read = capture_read});
    bool ok = stream != NULL, cut = false;
    size_t budget = 8 * 1024 * 1024;
    for (size_t i = 0; ok && i < count; ++i)
        if (strchr(files[i].path, ':'))
            ok = window_blob(stream, &files[i], &budget, scope, --remaining == 0, &cut);
    if (stream) {
        ok = ok && (cut || getc(stream) == EOF) && !ferror(stream);
        fclose(stream);
    }
    int status;
    bool reaped = capture_reap(&reader, child, &status);
    if (reader.expired) return capture_timeout(cmd, 30);
    if (!ok || !reaped) return DEFER;
    if (WIFEXITED(status) && WEXITSTATUS(status) == 0) return 0;
    return cut && WIFSIGNALED(status) && WTERMSIG(status) == SIGPIPE ? 0 : DEFER;
}

/* A cold source query needs the parser. Keep each revision's original bytes
 * even if a branch or the index moves between processes. */
static void pass_window_blobs(struct window_file *files, size_t count) {
    int fd = capture_file();
    if (fd < 0) return;
    for (size_t i = 0; i < count; ++i) {
        struct window_file *f = &files[i];
        if (!f->blob) continue;
        if (!capture_block(fd, f->path, strlen(f->path) + 1) ||
            !capture_block(fd, f->blob, f->length + 1)) {
            close(fd);
            return;
        }
    }
    if (lseek(fd, 0, SEEK_SET)) close(fd);
    else source_candidates_fd = fd;
}

#ifdef COPS_CRYPTO
/* Share the bounded batch and parser handoff with line-based Git reads. */
static int git_symbols(const char *root, int id, struct symbol_query *q, bool json, struct output *out) {
    struct window_file files[32] = {0};
    const char *blobs[COUNT(files)];
    if (q->paths_count > COUNT(files)) return SOURCE_READ;
    for (size_t i = 0; i < q->paths_count; ++i) files[i].path = q->paths[i];
    int rc = SOURCE_READ;
    int result = window_blobs(files, q->paths_count, true);
    if (result) {
        if (result == 124) rc = result;
        goto done;
    }
    for (size_t i = 0; i < q->paths_count; ++i) {
        blobs[i] = files[i].blob;
        if (blobs[i] && memchr(blobs[i], 0, files[i].length)) goto done;
    }
    q->blobs = blobs;
    rc = symbol_result(root, id, q, json, out);
    if (rc == SOURCE_READ) pass_window_blobs(files, q->paths_count);
done:
    for (size_t i = 0; i < q->paths_count; ++i) free(files[i].blob);
    return rc;
}
#endif

static bool prepare_windows(struct window_file *file, long context, bool up_to) {
    if (file->tail) {
        if (file->tail >= LONG_MAX - context || file->count == COUNT(file->spans)) return false;
        file->tail += context;
    }
    for (size_t i = 0; i < file->count; ++i) {
        struct range *span = &file->spans[i];
        /* An overlapping request may hide a missing start once we merge. */
        if (up_to && span->first > file->last_start) file->last_start = span->first;
        if (span->last >= LONG_MAX - context) return false;
        span->first = span->first > context ? span->first - context : 1;
        span->last += context;
    }
    file->count = merge_ranges(file->spans, file->count);
    return true;
}

/* Split only after overlapping requests have merged. For non-tail Git reads
 * this also lets window_slices discard the omitted bytes as they arrive. */
static bool preview_windows(struct window_file *file, long edge) {
    if (!edge) return true;
    struct range selected[COUNT(file->spans)];
    size_t count = 0;
    for (size_t i = 0; i < file->count; ++i) {
        struct range r = file->spans[i];
        if (count == COUNT(selected)) return false;
        selected[count++] = r;
        if ((r.last - r.first) / 2 < edge) continue;
        if (count == COUNT(selected)) return false;
        file->gaps |= UINT64_C(1) << (count - 1);
        selected[count - 1].last = r.first + edge - 1;
        selected[count++] = (struct range){r.last - edge + 1, r.last};
    }
    memcpy(file->spans, selected, count * sizeof(*selected));
    file->count = count;
    return true;
}

/* Read only the requested UTF-8 prefix. A CR immediately before LF (or EOF)
 * stays visible at the width boundary. Skip a long suffix in blocks. */
static ssize_t window_prefix(FILE *stream, char *line, size_t width) {
    size_t bytes = 0, chars = 0;
    int c;
    while ((c = getc_unlocked(stream)) != EOF && c != '\n') {
        if ((c & 0xc0) != 0x80 && ++chars > width) {
            if (c == '\r' && ((c = getc_unlocked(stream)) == '\n' || c == EOF)) {
                line[bytes++] = '\r';
            } else {
                long skipped = 0;
                if (!skip_lines(stream, &skipped, 1)) return -2;
                memcpy(line + bytes, "…", 3);
                bytes += 3;
            }
            break;
        }
        if (bytes == 4 * width) return -2;
        line[bytes++] = (char)c;
    }
    line[bytes] = 0;
    if (ferror(stream)) return -2;
    return !bytes && c == EOF ? -1 : (ssize_t)bytes;
}

static bool read_windows(struct window_file *file, long context, bool bare, long width, long edge, struct text_window *w,
                         struct output *out) {
    FILE *stream = file->blob ? fmemopen(file->blob, file->length, "r") : open_log_input(file->path);
    if (!stream) return false;
    char *line = NULL;
    size_t capacity = 0;
    long number = 0;
    bool ok = false;
    struct range suffix = {0};
    off_t offset = 0;
    if (width && !(line = malloc(4 * (size_t)width + 4))) goto done;
    if (file->tail) {
        if (file->blob) {
            suffix.last = block_newlines(file->blob, file->length);
            if (file->length && file->blob[file->length - 1] != '\n') ++suffix.last;
            suffix.first = suffix.last > file->tail ? suffix.last - file->tail + 1 : 1;
        } else {
            long through = !bare ? LONG_MAX : file->count ? file->spans[file->count - 1].last + 1 : 0;
            if (!tail_position(fileno(stream), file->tail, through, &offset, &suffix)) goto done;
        }
        if (!suffix.last) goto done;
        file->spans[file->count++] = suffix;
        file->count = merge_ranges(file->spans, file->count);
        if (!preview_windows(file, edge)) goto done;
    }
    for (size_t i = 0; i < file->count; ++i) {
        struct range r = file->spans[i];
        if (file->blob && !file->tail) number = r.first - 1;
        else if (!file->blob && r.first == suffix.first) {
            if (fseeko(stream, offset, SEEK_SET)) goto done;
            number = r.first - 1;
        } else if (!skip_lines(stream, &number, r.first - 1)) goto done;
        while (number < r.last) {
            ssize_t length = width ? window_prefix(stream, line, (size_t)width) : getline(&line, &capacity, stream);
            if (length == -2) goto done;
            if (length < 0) {
                long required = file->last_start ? file->last_start : r.last - context;
                if (ferror(stream) || !feof(stream) || number < required) goto done;
                break;
            }
            if (length && line[length - 1] == '\n') line[--length] = 0;
            if (memchr(line, 0, (size_t)length) || !valid_utf8(line)) goto done;
            ++number;
            if (bare) append(out, "%s\n", line);
            else text_add_line(w, out, number, line, false);
            if (out->overflow) goto done;
        }
        if (file->gaps & (UINT64_C(1) << i)) w->omit_through = file->spans[i + 1].first - 1;
        text_flush(w, out);
        if (out->overflow) goto done;
    }
    ok = true;
done:
    free(line);
    fclose(stream);
    return ok;
}

static int source_windows(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    struct window_file files[32] = {0};
    size_t count = 0;
    long context = 2, width = 0, edge = 0;
    enum window_scope scope = NO_SCOPE;
    bool trailing = false, explicit_context = false, git = false, captured = false, bare = false, up_to = false;
#ifdef COPS_CRYPTO
    int dir = -1;
    hash_bytes_fn hash = NULL;
#endif
    int status = DEFER;
    struct text_window w = {.lines.capacity = 8192};
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (!strcmp(arg, "-G") || !strcmp(arg, "--git")) {
            if (count) trailing = true;
            git = true;
            continue;
        }
        bool git_up_to = !strcmp(arg, "-Gu") || !strcmp(arg, "-uG");
        bool up_to_width = !strncmp(arg, "-uW", 3) && arg[3];
        if (up_to_width || git_up_to || !strcmp(arg, "-u") || !strcmp(arg, "--up-to")) {
            if (explicit_context || scope || edge || bare) goto done;
            if (count) trailing = true;
            git |= git_up_to;
            up_to = true;
            context = 0;
            if (up_to_width && !positive(arg + 3, &width)) goto done;
            continue;
        }
        bool git_bare = !strcmp(arg, "-Gb") || !strcmp(arg, "-bG");
        bool bare_width = !strncmp(arg, "-bW", 3) && arg[3];
        if (bare_width || git_bare || !strcmp(arg, "-b") || !strcmp(arg, "--bare")) {
            if (explicit_context || scope || edge || up_to) goto done;
            if (count) trailing = true;
            git |= git_bare;
            bare = true;
            context = 0;
            if (bare_width && !positive(arg + 3, &width)) goto done;
            continue;
        }
        const char *columns = numeric_option(argc, argv, &i, 'W', "--width");
        if (!strncmp(arg, "-GW", 3) && arg[3]) {
            git = true;
            columns = arg + 3;
        }
        if (columns) {
            if (count) trailing = true;
            if (scope || !positive(columns, &width)) goto done;
            continue;
        }
        const char *preview = numeric_option(argc, argv, &i, 'p', "--preview");
        if (!strncmp(arg, "-Gp", 3) && arg[3]) {
            git = true;
            preview = arg + 3;
        }
        if (preview) {
            if (count) trailing = true;
            if (bare || up_to || explicit_context || scope || !positive(preview, &edge)) goto done;
            context = 0;
            continue;
        }
        const char *value = numeric_option(argc, argv, &i, 'C', "--context");
        if (!strncmp(arg, "-GC", 3) && arg[3]) {
            git = true;
            value = arg + 3;
        }
        bool body = !strcmp(arg, "-s") || !strcmp(arg, "--scope");
        bool locations = !strcmp(arg, "-l") || !strcmp(arg, "--locations");
        if (!strcmp(arg, "-Gs") || !strcmp(arg, "-sG")) git = body = true;
        if (!strcmp(arg, "-Gl") || !strcmp(arg, "-lG")) git = locations = true;
        if (value || body || locations || !strcmp(arg, "--json")) {
            if (count) trailing = true;
            if (value) {
                if (bare || up_to || edge || scope || !context_size(value, &context)) goto done;
                explicit_context = true;
            } else if (body || locations) {
                if (scope || bare || up_to || explicit_context || width || edge) goto done;
                scope = body ? SCOPE_BODY : SCOPE_LOCATION;
            } else json = true;
            continue;
        }
        char path[PATH_MAX];
        const char *colon = strrchr(arg, ':');
        if (trailing || *arg == '-' || !colon || colon == arg ||
            !lookup_path(path, arg, (size_t)(colon - arg)) || *path == '~' || *path == '"' ||
            !py_printable(path)) goto done;
        size_t f = 0;
        while (f < count && strcmp(files[f].path, path)) ++f;
        if (f == count) {
            if (count == COUNT(files) || !(files[f].path = strdup(path))) goto done;
            files[count++].count = 0;
        }
        const char *p = colon + 1;
        for (;;) {
            char part[64];
            size_t len = strcspn(p, ",");
            if (len >= sizeof(part) || files[f].count == COUNT(files[f].spans)) goto done;
            memcpy(part, p, len);
            part[len] = 0;
            if (*part == '-') {
                long tail;
                if (!positive(part + 1, &tail)) goto done;
                if (tail > files[f].tail) files[f].tail = tail;
            } else if (!parse_range(part, &files[f].spans[files[f].count++])) goto done;
            if (!p[len]) break;
            p += len + 1;
        }
    }
    if (json) width = 0;
    if (!count || width > TEXT_LIMIT || (out->batched && (git || scope || json))) goto done;
    if (git || scope)
        for (size_t i = 0; i < count; ++i)
            if (gzip_path(files[i].path)) goto done;
    if (scope) {
        for (size_t i = 0; i < count; ++i)
            if (files[i].tail) goto done;
        status = SOURCE_READ;
    } else {
        for (size_t i = 0; i < count; ++i)
            if (!prepare_windows(&files[i], context, up_to) ||
                (!files[i].tail && !preview_windows(&files[i], edge))) goto done;
    }
    if (git) {
        int result = window_blobs(files, count, scope);
        if (result) {
            if (result == 124) status = result;
            goto done;
        }
        if (scope) {
            for (size_t i = 0; i < count; ++i)
                if (files[i].blob && memchr(files[i].blob, 0, files[i].length)) goto done;
            captured = true;
        }
    }
#ifdef COPS_CRYPTO
    if (scope && (dir = source_index_open(source_root(), &hash)) < 0) goto done;
#else
    if (scope) goto done;
#endif
    out->capacity = 8192;
    out->json = json;
    if (json) bare = false;
    if (json) append(out, "{\"blocks\":[");
    for (size_t i = 0; i < count; ++i) {
        if (!bare && !text_path(&w, out, files[i].path, count == 1)) goto done;
#ifdef COPS_CRYPTO
        if (scope) {
            if (!read_scopes(dir, hash, &files[i], scope == SCOPE_BODY, false, &w, out)) goto done;
            continue;
        }
#endif
        if (!read_windows(&files[i], context, bare, width, edge, &w, out)) goto done;
    }
    if (json) append(out, "]}\n");
    status = 0;
done:
#ifdef COPS_CRYPTO
    if (dir >= 0) close(dir);
#endif
    if (status == SOURCE_READ) {
        if (captured) pass_window_blobs(files, count);
        release_output(out);
    }
    for (size_t i = 0; i < count; ++i) {
        free(files[i].blob);
        free(files[i].path);
    }
    free(w.lines.large);
    return status;
}
#endif
