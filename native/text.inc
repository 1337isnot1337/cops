static void at_row(struct output *out, long number, const char *line, bool match, long previous,
                   bool json) {
    if (json) {
        append(out, "%s{\"line\":%ld,\"text\":", previous ? "," : "", number);
        write_json_string(out, line);
        append(out, ",\"match\":%s}", match ? "true" : "false");
    } else {
        if (previous && number - previous > 1) append(out, "--\n");
        append(out, "%ld%c%s\n", number, match ? ':' : '-', line);
    }
}

struct search_options {
    const char *pattern, *paths[64], *globs[64];
    const char *dest;
    struct local_save *save;
    size_t paths_count, globs_count;
    long limit, context, skip, per_file, window;
    long *scope_total;
    bool fixed, word, ignore_case, json, hidden, counted, locations, ranges, scope, paths_only, tail, lean, unordered;
};

/* A plain search reads one match past its page to see whether more remain. */
static long search_stop(const struct search_options *o) {
    return o->counted || o->limit == LONG_MAX ? LONG_MAX : o->limit + 1;
}

/* The last K hits and their neighbors occupy at most K*(2*C+1) rows.
 * Reuse slots on dense input. Large requests can use the Python reader. */
struct recent_row {
    char *data;
    size_t capacity, offset, dropped;
    long number;
    bool match;
};

struct recent_page {
    struct recent_row *rows;
    size_t count, next, capacity, bytes;
    long omitted, probe;
};

static void recent_free(struct recent_page *p) {
    for (size_t i = 0; i < p->count; ++i) free(p->rows[i].data);
    free(p->rows);
}

static bool recent_begin(struct recent_page *p, const struct search_options *o,
                         struct search_options *scan) {
    if (o->limit > 16384 || o->skip > 16384 - o->limit || o->context > 256) return false;
    p->capacity = (size_t)(o->limit + o->skip) * (2 * o->context + 1);
    if (!p->capacity || p->capacity > 16384) return false;
    p->rows = calloc(p->capacity, sizeof(*p->rows));
    if (scan) {
        *scan = *o;
        scan->counted = true;
        scan->skip = 0;
        scan->limit = LONG_MAX;
    }
    return p->rows != NULL;
}

static bool recent_add(struct recent_page *p, const char *path, long number, bool match,
                       const char *line, size_t size, size_t offset, size_t dropped) {
    struct recent_row *r = &p->rows[p->next];
    size_t prefix = strlen(path) + 1, need = prefix + size + 1;
    if (need > r->capacity) {
        if (need - r->capacity > 16 * 1024 * 1024 - p->bytes) return false;
        char *data = realloc(r->data, need);
        if (!data) return false;
        r->data = data;
        p->bytes += need - r->capacity;
        r->capacity = need;
    }
    if (p->count < p->capacity) ++p->count;
    else p->omitted += r->match;
    memcpy(r->data, path, prefix);
    if (size) memcpy(r->data + prefix, line, size);
    r->data[prefix + size] = 0;
    r->match = match;
    r->number = number;
    r->offset = offset;
    r->dropped = dropped;
    if (++p->next == p->capacity) p->next = 0;
    return true;
}

#ifdef COPS_JANSSON
#include <jansson.h>
#include <sys/mman.h>
#include <sys/wait.h>

static const char *source_language(const char *s);

/* Explicit files can still produce an unsupported-language diagnostic.
 * A broad positive glob can include other types during traversal. */
static bool scope_path(const struct search_options *o, const char *path) {
    if (source_language(path)) return true;
    for (size_t i = 0; i < o->paths_count; ++i)
        if (!strcmp(path, o->paths[i])) return true;
    return false;
}
#endif

/* Plain headers use 1,2 for a pair and 1-3 for longer runs. A zero
 * finishes the pending run and resets the separator for the next list. */
struct hit_run { int64_t first, last; };

static void hit_number(struct output *out, struct hit_run *run, int64_t n) {
    if (run->first && run->last != n - 1) {
        if (run->first != run->last)
            append(out, "%c%" PRId64, run->first == run->last - 1 ? ',' : '-', run->last);
        run->first = 0;
    }
    if (n && !run->first) {
        append(out, "%s%" PRId64, run->last ? "," : "", n);
        run->first = n;
    }
    run->last = n;
}

/* The literal reader (54) shares the formatters without linking Jansson.
 * With context, only the current contiguous range needs to be buffered.
 * Its header includes the last line and all selected matching line numbers. */
struct text_window {
    char path[TEXT_LIMIT + 1];
    int64_t first, last, range, omit_through, first_hit;
    struct output lines, matches;
    struct hit_run hits;
    bool emitted, numbered;
    struct recent_page *recent;
};

static void text_flush(struct text_window *w, struct output *out) {
    if (w->range) {
        if (out->json) append(out, "[%" PRId64 ",%" PRId64 "]", w->range, w->last);
        else if (w->range == w->last) append(out, "%" PRId64, w->range);
        else append(out, "%" PRId64 "-%" PRId64, w->range, w->last);
        w->range = 0;
        return;
    }
    if (!w->first) {
        if (w->hits.first) {
            hit_number(out, &w->hits, 0);
            append(out, ":%s\n", output_text(&w->lines));
            w->lines.size = 0;
        }
        return;
    }
    int64_t radius = 0;
    if (w->hits.first) {
        if (w->first_hit - w->first == w->last - w->hits.last) radius = w->first_hit - w->first;
        hit_number(&w->matches, &w->hits, 0);
        if (w->matches.overflow) out->overflow = true;
    }
    const char *lines = w->lines.large ? w->lines.large : w->lines.bytes;
    const char *numbers = w->matches.large ? w->matches.large : w->matches.bytes;
    if (out->json) {
        append(out, "%s{\"path\":", w->emitted ? "," : "");
        write_json_string(out, w->path);
        append(out, ",\"first\":%" PRId64 ",\"last\":%" PRId64,
               w->first, w->last);
        if (w->matches.size) append(out, ",\"matches\":[%s]", numbers);
        append(out, ",\"lines\":[%s]", lines);
        if (w->omit_through) append(out, ",\"omitted\":[%" PRId64 ",%" PRId64 "]",
                                    w->last + 1, w->omit_through);
        append(out, "}");
    } else {
        if (radius) append(out, "@@%s±%" PRId64, numbers, radius);
        else {
            append(out, "@@%" PRId64 "-%" PRId64, w->first, w->last);
            if (w->matches.size) append(out, ":%s", numbers);
        }
        append(out, "\n%s", lines);
        if (w->omit_through) append(out, "... %" PRId64 "-%" PRId64 "\n",
                                    w->last + 1, w->omit_through);
    }
    w->first = w->omit_through = 0;
    w->emitted = true;
    w->lines.size = w->matches.size = 0;
}

#ifdef COPS_JANSSON
static void text_add_line(struct text_window *w, struct output *out, int64_t number,
                          const char *line, bool match) {
    if (!w->first) w->first = number;
    w->last = number;
    if (match) {
        if (out->json) append(&w->matches, "%s%" PRId64, w->matches.size ? "," : "", number);
        else {
            if (!w->matches.size) w->first_hit = number;
            hit_number(&w->matches, &w->hits, number);
        }
    }
    if (out->json) {
        if (w->lines.size) append(&w->lines, ",");
        write_json_string(&w->lines, line);
    } else {
        append(&w->lines, "%s\n", line);
    }
    if (w->matches.overflow || w->lines.overflow) out->overflow = true;
}
#endif

static void text_emit_match(struct output *out, const char *path, int64_t number,
                            const char *line, bool first, size_t column) {
    if (out->json) {
        append(out, "%s{\"path\":", first ? "" : ",");
        write_json_string(out, path);
        if (column) append(out, ",\"line\":%" PRId64 ",\"column\":%zu,\"text\":", number, column);
        else append(out, ",\"line\":%" PRId64 ",\"text\":", number);
        write_json_string(out, line);
        append(out, "}");
    } else if (column) {
        append(out, "%" PRId64 ":%zu:%s\n", number, column, line);
    } else {
        append(out, "%" PRId64 ":%s\n", number, line);
    }
}

/* Keep just one complete match until its text or file changes. Column
 * previews and context windows have their own per-line rendering. */
static void text_match(struct text_window *w, struct output *out, const char *path,
                       int64_t number, const char *line, bool first) {
    if (out->json) {
        text_emit_match(out, path, number, line, first, 0);
        return;
    }
    if (w->hits.first && (number <= w->hits.last || strcmp(output_text(&w->lines), line)))
        text_flush(w, out);
    if (!w->hits.first) {
        append_bytes(&w->lines, line, strlen(line));
        if (w->lines.overflow) out->overflow = true;
    }
    hit_number(out, &w->hits, number);
}

#ifdef COPS_JANSSON
/* Columns count bytes. Walk complete UTF-8 characters in either direction. */
static bool match_window(struct output *out, const char *path, int64_t number, const char *line,
                         size_t length, size_t offset, size_t dropped, long radius, bool first) {
    if (offset > length) return false;
    size_t column = dropped + offset + 1;
    while (offset && offset < length && (line[offset] & 0xc0) == 0x80) --offset;
    size_t left = offset, right = offset;
    for (long i = 0; left && i < radius; ++i)
        do --left; while (left && (line[left] & 0xc0) == 0x80);
    for (long i = 0; right < length && i < radius; ++i)
        do ++right; while (right < length && (line[right] & 0xc0) == 0x80);
    char text[4 * TEXT_LIMIT + 7];
    if (right - left > 4 * TEXT_LIMIT) return false;
    size_t used = 0;
    if (left) {
        memcpy(text, "…", 3);
        used += 3;
    }
    memcpy(text + used, line + left, right - left);
    used += right - left;
    if (right < length) {
        memcpy(text + used, "…", 3);
        used += 3;
    }
    text[used] = 0;
    if (!valid_utf8(text)) return false;
    text_emit_match(out, path, number, text, first, column);
    return !out->overflow;
}
#endif

static bool text_path(struct text_window *w, struct output *out, const char *path, bool single) {
    if (!strcmp(w->path, path)) return true;
    if (strlen(path) > TEXT_LIMIT) return false;
    if (w->hits.first) text_flush(w, out);
    strcpy(w->path, path);
    if (!out->json && !single) {
        if (py_printable(path)) append(out, "%s", path);
        else write_json_string(out, path);
        append(out, "\n");
    }
    return true;
}

#ifdef COPS_JANSSON
static void text_begin(const struct search_options *o, struct output *out) {
    out->capacity = 8192;
    out->json = o->json;
    if (o->scope_total) return;
    if (o->json) append(out, o->locations ? "{\"locations\":[" :
                             o->context ? "{\"blocks\":[" : "{\"matches\":[");
}
#endif

static bool text_location(struct text_window *w, struct output *out, const char *path,
                          int64_t number, const struct search_options *o) {
    if (w->recent) return recent_add(w->recent, path, number, true, NULL, 0, 0, 0);
    bool changed = !w->emitted || strcmp(w->path, path);
    if (w->range) {
        if (!changed && w->last == number - 1) {
            w->last = number;
            return true;
        }
        text_flush(w, out);
    }
    if (changed) {
        if (!text_path(w, out, path, true)) return false;
        if (o->scope) {
            /* Share a page of path NUL line,line,... pairs with either parser. */
            if (w->emitted) append_bytes(out, "", 1);
            append_bytes(out, path, strlen(path) + 1);
        } else {
            if (w->emitted) append(out, out->json ? "]}," : "\n");
            if (out->json) append(out, "{\"path\":");
            if (out->json || !py_printable(path)) write_json_string(out, path);
            else append(out, "%s", path);
            if (out->json) append(out, o->ranges ? ",\"ranges\":[" : ",\"lines\":[");
            else append(out, ":");
        }
        w->emitted = true;
    } else append(out, ",");
    if (o->ranges) w->range = w->last = number;
    else append(out, "%" PRId64, number);
    return !out->overflow;
}

#ifdef COPS_JANSSON
static int text_finish(const struct search_options *o, struct output *out, long total) {
    if (o->scope_total) {
        *o->scope_total = total;
        return total > o->skip ? 0 : 1;
    }
    if (o->locations && o->limit && total > o->skip) append(out, o->json ? "]}" : "\n");
    if (o->json) append(out, "]");
    if (o->counted) {
        if (o->json) append(out, ",\"total\":%ld", total);
        else {
            char title[64];
            size_t n = (size_t)snprintf(title, sizeof(title), "%ld match%s\n", total, total == 1 ? "" : "es");
            char *data = output_space(out, n);
            if (!data) return DEFER;
            memmove(data + n, data, out->size);
            memcpy(data, title, n);
            out->size += n;
            data[out->size] = 0;
        }
    }
    if (o->limit && total - o->skip > o->limit)
        append(out, o->json ? ",\"next\":%ld" : "+ -s %ld\n", o->skip + o->limit);
    if (o->json) append(out, "}\n");
    return total > o->skip ? 0 : 1;
}

/* Keep ripgrep's file discovery, ignores, encoding detection and match ordering. */
static int text_match_record(json_t *event, bool single, bool first, const struct search_options *o, bool tail,
                             struct text_window *w, struct output *out) {
    const char *type, *path, *source;
    json_int_t number;
    if (json_unpack(event, "{s:s}", "type", &type)) return DEFER;
    bool match = !strcmp(type, "match");
    bool context = o->context != 0;
    if (!match && (!context || strcmp(type, "context")))
        return tail && !strcmp(type, "end") ? -1 : 0;
    if (o->locations) {
        if (json_unpack(event, "{s:{s:{s:s},s:I}}", "data", "path", "text", &path,
                        "line_number", &number) || number < 1) return DEFER;
        return text_location(w, out, path, number, o) ? 1 : DEFER;
    }
    if (json_unpack(event, "{s:{s:{s:s},s:{s:s},s:I}}", "data", "path", "text", &path,
                    "lines", "text", &source, "line_number", &number) || number < 1)
        return DEFER; /* Invalid UTF-8 is base64 encoded by rg. */
    bool changed = strcmp(w->path, path) != 0;
    if (context && (changed || w->last != number - 1)) text_flush(w, out);
    if (changed && !text_path(w, out, path, single)) return DEFER;
    size_t n = strlen(source);
    if (n && source[n - 1] == '\n') --n;
    if (o->window) {
        json_t *parts = json_object_get(json_object_get(event, "data"), "submatches");
        json_int_t pos = (json_int_t)n;
        if (!json_is_array(parts) || (json_array_size(parts) &&
            json_unpack(json_array_get(parts, 0), "{s:I}", "start", &pos))) return DEFER;
        return match_window(out, path, number, source, n, (size_t)pos, 0, o->window, first) ? 1 : DEFER;
    }
    char line[4 * TEXT_LIMIT];
    if (n >= sizeof(line)) return DEFER;
    memcpy(line, source, n);
    line[n] = '\0';
    if (context)
        text_add_line(w, out, number, line, match && !tail);
    else
        text_match(w, out, path, number, line, first);
    return match ? 1 : 0;
}

enum { RETRY_JSON = -1 };
enum rg_format { RG_JSON, RG_COLUMNS, RG_COUNTS, RG_STATS };
static int text_search_stream(const char *const cmd[], bool single, enum rg_format format,
                              const struct search_options *o, struct output *out);

/* Lean declarations use the existing column-one convention. */
static bool lean_decl(const char *p) {
    static const char *const modifiers[] = {"private", "protected", "noncomputable", "partial",
                                             "unsafe", "scoped", "local"};
    static const char *const keywords[] = {"theorem", "lemma", "def", "abbrev", "structure",
                                           "inductive", "class", "instance", "axiom", "opaque", "example"};
    while (p[0] == '@' && p[1] == '[') {
        size_t depth = 1;
        bool quoted = false;
        p += 2;
        while (*p && *p != '\n' && depth) {
            if (quoted && *p == '\\' && p[1]) ++p;
            else if (*p == '"') quoted = !quoted;
            else if (quoted) { ++p; continue; }
            else if (*p == '[') ++depth;
            else if (*p == ']') --depth;
            ++p;
        }
        if (depth) return false;
        while (*p == ' ' || *p == '\t') ++p;
    }
    for (;;) {
        const char *start = p;
        while (*p >= 'a' && *p <= 'z') ++p;
        size_t len = (size_t)(p - start);
        for (size_t i = 0; i < COUNT(keywords); ++i)
            if (strlen(keywords[i]) == len && !strncmp(start, keywords[i], len))
                return *p && strchr(" \t\r:{[(", *p);
        bool modifier = false;
        for (size_t i = 0; i < COUNT(modifiers); ++i)
            if (strlen(modifiers[i]) == len && !strncmp(start, modifiers[i], len)) modifier = true;
        if (!modifier || (*p != ' ' && *p != '\t')) return false;
        while (*p == ' ' || *p == '\t') ++p;
    }
}

static bool lean_scan(const char *p, size_t *depth, bool *string) {
    bool match = !*depth && !*string && lean_decl(p);
    while (*p && *p != '\n') {
        if (*depth) {
            if (p[0] == '/' && p[1] == '-') { ++*depth; p += 2; }
            else if (p[0] == '-' && p[1] == '/') { --*depth; p += 2; }
            else ++p;
        } else if (*string) {
            if (*p == '\\' && p[1]) p += 2;
            else if (*p == '"') { *string = false; ++p; }
            else ++p;
        } else if (p[0] == '-' && p[1] == '-') break;
        else if (p[0] == '/' && p[1] == '-') { ++*depth; p += 2; }
        else if (!strncmp(p, "'\"'", 3)) p += 3;
        else if (!strncmp(p, "'\\\"'", 4)) p += 4;
        else if (*p == '"') { *string = true; ++p; }
        else ++p;
    }
    return match;
}

/* Markdown and Python prefixes. Lean declarations need a stateful scan. */
static bool text_prefix(int id, const char *line) {
    if (id == 110) {
        if (*line != '#') return false;
        int n = 1;
        while (n < 6 && line[n] == '#') ++n;
        return line[n] == ' ';
    }
    if (*line == 'd') return !strncmp(line, "def ", 4);
    return (*line == 'a' && !strncmp(line, "async def ", 10)) ||
           (*line == 'c' && !strncmp(line, "class ", 6));
}

static int text_prefixes(int id, const char *path, const struct search_options *o, struct output *out) {
    if (!valid_utf8(path)) return DEFER;
    char *data = small_text(path, 1024 * 1024);
    if (!data) return DEFER;
    if (!strncmp(data, "\xef\xbb\xbf", 3) || !valid_utf8(data)) {
        free(data);
        return DEFER;
    }
    text_begin(o, out);
    long number = 1, hits = 0, stop = search_stop(o);
    char *p = data;
    struct text_window w = {.lines.capacity = 8192};
    if (id == 112) {
        size_t depth = 0;
        bool string = false;
        while (p && *p && hits < stop && !out->overflow) {
            char *next = strchr(p, '\n');
            if (next) *next++ = 0;
            if (lean_scan(p, &depth, &string) && ++hits <= o->limit)
                text_match(&w, out, path, number, p, hits == 1);
            p = next;
            ++number;
        }
    } else {
        while (p && hits < stop && !out->overflow) {
            /* A literal space is mandatory in every prefix. Count intervening
             * lines in bulk, even in a file with hundreds of thousands of rows. */
            char *space = strchr(p, ' ');
            if (!space) break;
            char *prev = memrchr(p, '\n', (size_t)(space - p));
            if (prev) {
                number += block_newlines(p, (size_t)(prev + 1 - p));
                p = prev + 1;
            }
            char *next = strchr(space, '\n');
            if (next) *next++ = 0;
            if (text_prefix(id, p) && ++hits <= o->limit)
                text_match(&w, out, path, number, p, hits == 1);
            p = next;
            ++number;
        }
    }
    text_flush(&w, out);
    free(w.lines.large);
    free(data);
    return text_finish(o, out, hits);
}

static int text_search(int id, int argc, char **argv, bool json, struct output *out) {
    static const char *const patterns[] = {"^#{1,6} ", "^(async def |def |class )",
                                           "^(@\\[|[a-z]+)|/-|-/|\""};
    const char *cmd[80] = {"rg", "--no-config", "--json", "--line-number", "-e",
                           patterns[id - 110]};
    size_t args = 6;
    cmd[args++] = "--sort=path";
    cmd[args++] = "--";
    const size_t first_path = args;
    bool single = false, paths_ended = false;
    long limit = 20;
    for (int i = 0; i < argc; ++i) {
        const char *value = numeric_option(argc, argv, &i, 'n', "--limit");
        if (value) {
            if (!positive(value, &limit)) return DEFER;
            paths_ended = args > first_path;
        } else {
            if (argv[i][0] == '-' || paths_ended || args == COUNT(cmd) - 1) return DEFER;
            struct stat st;
            if (stat(argv[i], &st) || !(S_ISREG(st.st_mode) || S_ISDIR(st.st_mode))) return DEFER;
            single = args == first_path && S_ISREG(st.st_mode);
            cmd[args++] = argv[i];
        }
    }
    if (args == first_path) cmd[args] = ".";
    struct search_options opts = {.limit = limit, .json = json, .lean = id == 112};
    if (single) {
        int rc = text_prefixes(id, cmd[first_path], &opts, out);
        if (rc != DEFER) return rc;
    }
    if (out->batched) return DEFER;
    return text_search_stream(cmd, single, RG_JSON, &opts, out);
}

enum { MAX_PRIOR_LINES = 256 };
struct context_page {
    struct text_window window;
    char *long_line;
    char path[TEXT_LIMIT + 1];
    char *before[MAX_PRIOR_LINES];
    long previous, kept, remaining;
    char match_path[TEXT_LIMIT + 1];
    long last_match, file_hits;
};

static bool context_row(struct context_page *page, const struct search_options *o, struct output *out,
                        bool single, const char *path, long number, bool match, const char *line, long *count) {
    bool tail = *count - o->skip >= o->limit;
    *count += match;
    if ((tail && !page->remaining) || o->skip - *count >= o->context) return true;
    if (!valid_utf8(path) || !valid_utf8(line)) return false;
    bool contiguous = page->previous == number - 1 && !strcmp(page->path, path);
    if (*count <= o->skip) {
        if (!contiguous) {
            if (strlen(path) > TEXT_LIMIT) return false;
            strcpy(page->path, path);
            page->kept = 0;
        }
        size_t slot = (size_t)(number % o->context);
        free(page->before[slot]);
        if (!(page->before[slot] = strdup(line))) return false;
        if (page->kept < o->context) ++page->kept;
        page->previous = number;
        return true;
    }
    struct text_window *w = &page->window;
    if (strcmp(w->path, path) || w->last != number - 1) {
        if (tail) {
            page->remaining = 0;
            return true;
        }
        text_flush(w, out);
        if (!text_path(w, out, path, single)) return false;
    }
    if (contiguous)
        for (long n = number - page->kept; n < number; ++n)
            text_add_line(w, out, n, page->before[n % o->context], false);
    page->kept = 0;
    text_add_line(w, out, number, line, match && !tail);
    if (tail) --page->remaining;
    else if (match) page->remaining = o->context;
    return !out->overflow;
}

/* With -C, ':' marks a match and '-' a neighbor. Only the first selected
 * match can need lines from a skipped page. Save at most C of those, and
 * never mark skipped or trailing matches in the rendered window. */
static bool context_column(struct context_page *page, const struct search_options *o, struct output *out,
                           bool single, char *path, char *digits, long *count) {
    char *delimiter;
    errno = 0;
    long number = strtol(digits, &delimiter, 10);
    bool match = *delimiter == ':';
    if (errno || number <= 0 || (!match && *delimiter != '-')) return false;
    /* rg reports further matches inside the final context window. */
    if (match && o->per_file) {
        if (number <= page->last_match || strcmp(path, page->match_path)) {
            if (strlen(path) > TEXT_LIMIT) return false;
            strcpy(page->match_path, path);
            page->file_hits = 0;
        }
        page->last_match = number;
        match = ++page->file_hits <= o->per_file;
    }
    if (page->window.recent) {
        *count += match;
        return recent_add(page->window.recent, path, number, match, delimiter + 1, strlen(delimiter + 1), 0, 0);
    }
    return context_row(page, o, out, single, path, number, match, delimiter + 1, count);
}

static void context_clear(struct context_page *page) {
    free(page->long_line);
    free(page->window.lines.large);
    free(page->window.matches.large);
    for (size_t i = 0; i < COUNT(page->before); ++i) free(page->before[i]);
}

/* Translate a backward offset once the final count is known. Replay just
 * the retained records through the ordinary forward renderers. */
static bool recent_emit(const struct recent_page *p, const struct search_options *o, bool single,
                        struct output *out, long total) {
    if (total <= o->skip) return true;
    struct search_options selected = *o;
    long end = total - o->skip, count = p->omitted;
    selected.limit = o->limit < end ? o->limit : end;
    selected.skip = end - selected.limit;
    struct context_page page = {.window = {.lines.capacity = 8192, .matches.capacity = 8192}};
    struct text_window *w = &page.window;
    bool ok = true;
    size_t pos = p->count == p->capacity ? p->next : 0;
    for (size_t i = 0; ok && i < p->count; ++i) {
        const struct recent_row *r = &p->rows[pos];
        if (++pos == p->capacity) pos = 0;
        const char *path = r->data, *line = path + strlen(path) + 1;
        if (o->context) {
            ok = context_row(&page, &selected, out, single, path, r->number, r->match, line, &count);
            continue;
        }
        if (++count <= selected.skip) continue;
        if (count > end) break;
        bool first = count == selected.skip + 1;
        if (!valid_utf8(path)) ok = false;
        else if (o->locations) ok = text_location(w, out, path, r->number, o);
        else if (!text_path(w, out, path, single)) ok = false;
        else if (o->window) ok = match_window(out, path, r->number, line, strlen(line), r->offset,
                                               r->dropped, o->window, first);
        else if (!valid_utf8(line)) ok = false;
        else text_match(w, out, path, r->number, line, first);
    }
    if (ok) text_flush(w, out);
    context_clear(&page);
    return ok && !out->overflow;
}

/* With --column the fields are path\0number\0[column\0]text. A final
 * zero-width hit can omit the column, even on a line like 12:34. */
static char *window_field(char *p, char *end, size_t dropped, size_t *offset) {
    char *sep = memchr(p, 0, (size_t)(end - p));
    if (!sep) {
        *offset = (size_t)(end - p);
        return p;
    }
    char *stop;
    errno = 0;
    long col = strtol(p, &stop, 10);
    if (errno || col < 1 || stop != sep || (size_t)col <= dropped) return NULL;
    *offset = (size_t)col - 1 - dropped;
    return sep + 1;
}

/* For counts, locations and rows outside the page, only the header is
 * needed. Keep it until LF so a long line still counts exactly once. */
static bool trim_columns(char *buffer, size_t *used, size_t *dropped,
                         const struct search_options *o, long count) {
    if (o->limit && o->context) return false;
    char *end = buffer + *used, *path = memchr(buffer, 0, *used);
    if (!path || path - buffer > TEXT_LIMIT) return false;
    char *number = memchr(path + 1, o->window ? 0 : ':', (size_t)(end - path - 1));
    if (!number || number - path > 21) return false;
    if (o->locations || count < o->skip || count - o->skip >= o->limit) {
        *used = (size_t)(number - buffer) + 1;
        return true;
    }
    /* Keep up to four bytes per character around the first hit and one
     * extra character on either side for the clipping markers. */
    if (!o->window || o->window > TEXT_LIMIT) return false;
    size_t offset;
    char *line = window_field(number + 1, end, *dropped, &offset);
    if (!line || line - number > 22 || memchr(line, 0, (size_t)(end - line))) return false;
    size_t keep = 4 * ((size_t)o->window + 1), length = (size_t)(end - line);
    size_t first = offset > keep ? offset - keep : 0;
    if (first > length) first = length;
    if (length > offset + keep) length = offset + keep;
    *dropped += first;
    memmove(line, line + first, length - first);
    *used = (size_t)(line - buffer) + length - first;
    return true;
}

/* --null --with-filename -n produces path\0number:line\n. Count the
 * whole stream without requesting match offsets or parsing submatches.
 * A filename containing LF or a binary notice needs the JSON reader. */
static bool read_columns(int fd, bool single, const struct search_options *o, struct output *out,
                         long *count, struct context_page *page) {
    char local[64 * 1024], *buffer = local;
    size_t capacity = sizeof(local), used = 0, dropped = 0;
    const long stop = search_stop(o);
    struct text_window *w = &page->window;
    while (!out->overflow && used < capacity) {
        ssize_t n = read(fd, buffer + used, capacity - used);
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0) return !n && !used;
        char *p = buffer, *end = buffer + used + n, *lf;
        for (lf = memchr(p + used, '\n', n); lf; lf = memchr(p, '\n', (size_t)(end - p))) {
            char *sep = memchr(p, 0, (size_t)(lf - p));
            if (!sep || sep == p || sep + 1 == lf || !isdigit((unsigned char)sep[1]) ||
                *count == LONG_MAX) return false;
            if (o->scope && !scope_path(o, p)) {
                p = lf + 1;
                continue;
            }
            if (o->context && o->limit) {
                *lf = 0;
                if (memchr(sep + 1, 0, (size_t)(lf - sep - 1)) ||
                    !context_column(page, o, out, single, p, sep + 1, count)) return false;
                if (*count >= stop && !page->remaining) return true;
                p = lf + 1;
                continue;
            }
            if (*count >= o->skip && *count - o->skip < o->limit) {
                *lf = 0;
                char *colon;
                errno = 0;
                long number = strtol(sep + 1, &colon, 10);
                if (errno || number <= 0 || !valid_utf8(p)) return false;
                if (o->window) {
                    if (colon >= lf || *colon) return false;
                    size_t offset;
                    char *line = window_field(colon + 1, lf, dropped, &offset);
                    if (!line || memchr(line, 0, (size_t)(lf - line))) return false;
                    if (w->recent) {
                        if (!recent_add(w->recent, p, number, true, line, lf - line, offset, dropped)) return false;
                    } else if (!text_path(w, out, p, single) ||
                               !match_window(out, p, number, line, (size_t)(lf - line), offset, dropped,
                                             o->window, *count == o->skip)) return false;
                } else if (*colon != ':') return false;
                else if (o->locations) {
                    if (!text_location(w, out, p, number, o)) return false;
                } else if (w->recent) {
                    size_t size = (size_t)(lf - colon - 1);
                    if (memchr(colon + 1, 0, size) ||
                        !recent_add(w->recent, p, number, true, colon + 1, size, 0, 0)) return false;
                } else {
                    if (memchr(colon + 1, 0, (size_t)(lf - colon - 1)) ||
                        !valid_utf8(colon + 1) || !text_path(w, out, p, single)) return false;
                    text_match(w, out, p, number, colon + 1, *count == o->skip);
                }
            }
            ++*count;
            dropped = 0;
            if (*count >= stop) return true;
            p = lf + 1;
        }
        used = (size_t)(end - p);
        if (p != buffer) memmove(buffer, p, used);
        if (used == capacity && !trim_columns(buffer, &used, &dropped, o, *count)) {
            if (capacity >= 1024 * 1024) return false;
            char *next = realloc(page->long_line, 2 * capacity);
            if (!next) return false;
            if (capacity == sizeof(local)) memcpy(next, local, used);
            capacity *= 2;
            page->long_line = buffer = next;
        }
    }
    return false;
}

/* Match rg --sort=path, which compares one path component at a time. */
static int recent_order(const void *a, const void *b) {
    const struct recent_row *x = a, *y = b;
    const unsigned char *p = (const unsigned char *)x->data, *q = (const unsigned char *)y->data;
    while (*p && *p == *q) { ++p; ++q; }
    if (*p != *q) return (*p == '/' ? 1 : *p ? *p + 1 : 0) - (*q == '/' ? 1 : *q ? *q + 1 : 0);
    return (x->number > y->number) - (x->number < y->number);
}

static bool text_columns(int fd, bool single, const struct search_options *o, struct output *out, long *count) {
    struct context_page page = {.window = {.lines.capacity = 8192, .matches.capacity = 8192}};
    struct recent_page recent __attribute__((cleanup(recent_free))) = {0};
    struct search_options scan;
    if (o->tail || o->unordered) {
        if (!recent_begin(&recent, o, &scan)) return false;
        page.window.recent = &recent;
    }
    bool ok = read_columns(fd, single, o->tail ? &scan : o, out, count, &page);
    if (o->unordered) {
        ok = ok && *count <= o->limit;
        if (ok) qsort(recent.rows, recent.count, sizeof(*recent.rows), recent_order);
    }
    if (ok && page.window.recent) ok = recent_emit(&recent, o, single, out, *count);
    else if (ok) text_flush(&page.window, out);
    context_clear(&page);
    return ok;
}

static int text_search_stream(const char *const cmd[], bool single, enum rg_format format,
                              const struct search_options *o, struct output *out) {
    bool compact = format == RG_COLUMNS;
    if (o->tail && !compact) return DEFER;
    if (!compact && (o->skip || o->per_file) && o->context && o->limit) return DEFER;
    text_begin(o, out);
    int errors = capture_fd(memfd_create("cops-rg-errors", MFD_CLOEXEC)), ends[2];
    if (errors < 0) return DEFER;
    if (!capture_pipe(ends)) {
        close(errors);
        return DEFER;
    }
    int input = capture_fd(open("/dev/null", O_RDONLY | O_CLOEXEC));
    pid_t child = input < 0 ? -1 : capture_launch(cmd, NULL, false, input, ends[1], errors, NULL);
    if (input >= 0) close(input);
    close(ends[1]);
    long count = 0;
    FILE *stream = child >= 0 && !compact ? fdopen(ends[0], "r") : NULL;
    bool complete = stream || (child >= 0 && compact && text_columns(ends[0], single, o, out, &count));
    if (!stream) close(ends[0]);
    if (stream) {
        char record[4 * TEXT_LIMIT];
        struct text_window w = {.lines.capacity = 8192, .matches.capacity = 8192};
        long remaining = o->limit ? o->context : 0;
        bool ignored = false, seen_total = false, lean_string = false;
        size_t lean_depth = 0;
        while ((count < search_stop(o) || remaining) && !out->overflow &&
               fgets(record, sizeof(record), stream)) {
            bool tail = count - o->skip >= o->limit;
            bool omit = count < o->skip || (tail && !remaining);
            char *lf = strchr(record, '\n');
            if (count == LONG_MAX || !lf) {
                complete = false;
                break;
            }
            if (format == RG_STATS) {
                /* A binary file can have earlier hits missing from --count. */
                if (lf > record && lf[-1] == '\r') --lf;
                *lf = 0;
                char *label = strchr(record, ' ');
                if (label && !strcmp(label, " matched lines")) {
                    *label = 0;
                    if (seen_total || (strcmp(record, "0") && !positive(record, &count))) {
                        complete = false;
                        break;
                    }
                    seen_total = true;
                }
                continue;
            }
            if (format == RG_COUNTS) {
                *lf = 0;
                long n;
                if (!positive(record, &n) || n > LONG_MAX - count) {
                    complete = false;
                    break;
                }
                count += n;
                continue;
            }
            if (omit && !o->lean && !strncmp(record, "{\"type\":\"match\",", 16)) {
                if (!ignored) ++count;
                continue;
            }
            /* Bound memory even if a single source line is arbitrarily long. */
            json_t *event = json_loads(record, o->locations ? JSON_ALLOW_NUL : 0, NULL);
            if (o->scope && event) {
                const char *type = json_string_value(json_object_get(event, "type"));
                if (type && !strcmp(type, "begin")) {
                    const char *path;
                    ignored = !json_unpack(event, "{s:{s:{s:s}}}", "data", "path", "text", &path)
                              && !scope_path(o, path);
                }
            }
            if (event && o->lean) {
                const char *type = json_string_value(json_object_get(event, "type"));
                if (type && !strcmp(type, "begin")) { lean_depth = 0; lean_string = false; }
                if (type && !strcmp(type, "match")) {
                    const char *source = NULL;
                    if (json_unpack(event, "{s:{s:{s:s}}}", "data", "lines", "text", &source)) {
                        json_decref(event);
                        complete = false;
                        break;
                    }
                    if (!lean_scan(source, &lean_depth, &lean_string)) {
                        json_decref(event);
                        continue;
                    }
                }
            }
            int match = DEFER;
            if (event && ignored) match = 0;
            else if (event && omit) {
                const char *type = json_string_value(json_object_get(event, "type"));
                if (type) match = !strcmp(type, "match");
            } else if (event)
                match = text_match_record(event, single, count == o->skip, o, tail, &w, out);
            json_decref(event);
            if (match == DEFER) {
                complete = false;
                break;
            }
            if (match < 0) {
                remaining = 0;
                continue;
            }
            if (tail && remaining) --remaining;
            count += match;
        }
        if (format == RG_STATS && !seen_total) complete = false;
        if (complete && !out->overflow) text_flush(&w, out);
        free(w.lines.large);
        free(w.matches.large);
        if (ferror(stream) || out->overflow) complete = false;
        fclose(stream);
    }

    bool cut = !o->tail && !o->counted && count >= search_stop(o);
    int status = 0;
    if (child > 0) {
        if (!complete || cut) kill(child, SIGTERM);
        pid_t ended;
        do {
            ended = waitpid(child, &status, 0);
        } while (ended < 0 && errno == EINTR);
        if (ended != child) complete = false;
    }
    struct stat st;
    bool diagnostic = fstat(errors, &st) || st.st_size;
    close(errors);
    if (diagnostic || child < 0 || out->overflow) return DEFER;
    if (!complete) return format == RG_JSON ? DEFER : RETRY_JSON;
    if ((WIFEXITED(status) && WEXITSTATUS(status) <= 1) ||
        (cut && WIFSIGNALED(status) && (WTERMSIG(status) == SIGTERM || WTERMSIG(status) == SIGPIPE)))
        return text_finish(o, out, count);
    return DEFER;
}
#endif
