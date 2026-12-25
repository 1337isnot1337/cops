static bool context_size(const char *value, long *size) {
    if (!strcmp(value, "0")) {
        *size = 0;
        return true;
    }
    return positive(value, size);
}

static bool search_options(int argc, char **argv, struct search_options *o, bool match, bool *bare) {
    bool positional = false, paths_done = false, context_set = false;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (!positional && !strcmp(arg, "--")) {
            positional = true;
        } else if (!positional && arg[0] == '-' && arg[1]) {
            /* argparse's paths=* consumes only one contiguous group of operands. */
            if (o->paths_count) paths_done = true;
            if (!strcmp(arg, "--ignore-case")) o->ignore_case = true;
            else if (bare && !strcmp(arg, "--bare")) *bare = true;
            else if (!strcmp(arg, "--count")) o->counted = true;
            else if (match && !strcmp(arg, "--tail")) o->tail = true;
            else if (match && (!strcmp(arg, "--per-file") || !strncmp(arg, "--per-file=", 11))) {
                const char *value = numeric_option(argc, argv, &i, 'p', "--per-file");
                if (!value || !positive(value, &o->per_file)) return false;
            }
            else if (match && (!strcmp(arg, "--window") || !strncmp(arg, "--window=", 9))) {
                const char *value = numeric_option(argc, argv, &i, 'W', "--window");
                if (!value || !positive(value, &o->window)) return false;
            }
            else if (!strcmp(arg, "--skip") || !strncmp(arg, "--skip=", 7)) {
                const char *value = numeric_option(argc, argv, &i, 's', "--skip");
                if (!value || !context_size(value, &o->skip)) return false;
                o->counted = true;
            }
            else if (match && !strcmp(arg, "--fixed-strings")) o->fixed = true;
            else if (match && !strcmp(arg, "--locations")) o->locations = true;
            else if (match && !strcmp(arg, "--ranges")) o->ranges = true;
            else if (match && !strcmp(arg, "--files-with-matches")) o->paths_only = true;
            else if (match && !strcmp(arg, "--scope")) o->scope = true;
            else if (match && !strcmp(arg, "--word-regexp")) o->word = true;
            else if (match && !strcmp(arg, "--context")) {
                context_set = true;
                if (++i == argc || !context_size(argv[i], &o->context)) return false;
            } else if (match && !strncmp(arg, "--context=", 10)) {
                context_set = true;
                if (!context_size(arg + 10, &o->context)) return false;
            }
            else if (!strcmp(arg, "--hidden")) o->hidden = true;
            else if (!strcmp(arg, "--glob") || !strncmp(arg, "--glob=", 7)) {
                const char *value = arg + 6;
                if (*value) ++value;
                else if (++i < argc && (argv[i][0] != '-' || !argv[i][1])) value = argv[i];
                else return false;
                if (o->globs_count == COUNT(o->globs)) return false;
                o->globs[o->globs_count++] = value;
            }
            else if (!strcmp(arg, "--json")) o->json = true;
            else if (!strcmp(arg, "--limit")) {
                if (++i == argc || !context_size(argv[i], &o->limit)) return false;
            } else if (!strncmp(arg, "--limit=", 8)) {
                if (!context_size(arg + 8, &o->limit)) return false;
            } else {
                for (const char *p = arg + 1; *p; ++p) {
                    if (*p == 'i') o->ignore_case = true;
                    else if (bare && *p == 'b') *bare = true;
                    else if (*p == 'c') o->counted = true;
                    else if (match && *p == 't') o->tail = true;
                    else if (match && *p == 'l') o->locations = true;
                    else if (match && *p == 'L') o->ranges = true;
                    else if (match && *p == 'f') o->paths_only = true;
                    else if (match && *p == 'S') o->scope = true;
                    else if (match && (*p == 'p' || *p == 'W')) {
                        const char *value = p + 1;
                        if (*value == '=') ++value;
                        else if (!*value && ++i < argc) value = argv[i];
                        if (!positive(value, *p == 'W' ? &o->window : &o->per_file)) return false;
                        break;
                    }
                    else if (*p == 's') {
                        const char *value = p + 1;
                        if (*value == '=') ++value;
                        else if (!*value && ++i < argc) value = argv[i];
                        if (!context_size(value, &o->skip)) return false;
                        o->counted = true;
                        break;
                    }
                    else if (match && *p == 'F') o->fixed = true;
                    else if (match && *p == 'w') o->word = true;
                    else if (match && *p == 'C') {
                        context_set = true;
                        const char *value = p + 1;
                        if (*value == '=') ++value;
                        else if (!*value && ++i < argc) value = argv[i];
                        if (!context_size(value, &o->context)) return false;
                        break;
                    }
                    else if (*p == 'g') {
                        const char *value = p + 1;
                        if (*value == '=') ++value;
                        else if (!*value) {
                            if (++i == argc || (argv[i][0] == '-' && argv[i][1])) return false;
                            value = argv[i];
                        }
                        if (o->globs_count == COUNT(o->globs)) return false;
                        o->globs[o->globs_count++] = value;
                        break;
                    }
                    else if (*p == 'n') {
                        const char *n = p + 1;
                        if (*n == '=') ++n;
                        else if (!*n && ++i < argc) n = argv[i];
                        if (!context_size(n, &o->limit)) return false;
                        break;
                    } else return false;
                }
            }
        } else if (!o->pattern) {
            o->pattern = arg;
        } else {
            if (paths_done || o->paths_count == COUNT(o->paths)) return false;
            o->paths[o->paths_count++] = arg;
        }
    }
    if (!o->limit) {
        o->counted = true;
        o->tail = false;
    }
    if (o->ranges && (o->locations || o->scope)) return false;
    if (o->ranges) o->locations = true;
    if (o->window && (context_set || o->locations || o->paths_only || o->scope)) return false;
    if (o->paths_only && (context_set || o->locations || o->scope || o->per_file)) return false;
    if (!o->pattern && !match && (o->globs_count || o->hidden || o->counted)) o->pattern = "";
    return o->pattern != NULL && !(context_set && (o->locations || o->scope));
}

static size_t search_scope_args(const struct search_options *o, const char **cmd, size_t n) {
    if (o->hidden) cmd[n++] = "--hidden";
    for (size_t i = 0; i < o->globs_count; ++i) {
        cmd[n++] = "--glob";
        cmd[n++] = o->globs[i];
    }
    if (o->scope && !o->hidden) cmd[n++] = "-g!.*";
    cmd[n++] = "--";
    for (size_t i = 0; i < o->paths_count; ++i) cmd[n++] = o->paths[i];
    return n;
}

static void begin_path_page(const struct search_options *o, struct output *out) {
    out->capacity = 8192;
    out->json = o->json;
    if (o->json) append(out, "{\"paths\":[");
}

static bool page_path(const struct search_options *o, struct output *out, const char *path, long found) {
    if (found <= o->skip || found - o->skip > o->limit) return true;
    if (!valid_utf8(path)) return false;
    if (o->json) {
        if (found - o->skip > 1) append(out, ",");
        write_json_string(out, path);
    } else if (o->counted) append(out, "%s%c", path, 0);
    else {
        if (*path != '"' && py_printable(path)) append(out, "%s", path);
        else write_json_string(out, path);
        append(out, "\n");
    }
    return !out->overflow;
}

static bool recent_paths(const struct recent_page *p, const struct search_options *o, struct output *out) {
    size_t pos = p->count == p->capacity ? p->next : 0;
    for (long i = o->skip; i < (long)p->count; ++i) {
        if (!page_path(o, out, p->rows[pos].data, i + 1)) return false;
        if (++pos == p->capacity) pos = 0;
    }
    return true;
}

static int finish_path_page(const struct search_options *o, struct output *out, long found);

#ifdef COPS_AVX2
/* On ASCII text compare 32 possible starts in parallel. Test both ends,
 * then verify the whole candidate (including punctuation) before use.
 * Let libc take over once false candidates outnumber the blocks scanned. */
__attribute__((target("avx2")))
static char *folded_literal(char *p, char *end, const char *pattern, size_t length) {
    const __m256i fold = _mm256_set1_epi8(32);
    const __m256i a = _mm256_set1_epi8(pattern[0] | 32);
    const __m256i b = _mm256_set1_epi8(pattern[length - 1] | 32);
    const char *start = p;
    size_t misses = 0;
    for (; (size_t)(end - p) >= length + 31; p += 32) {
        __m256i x = _mm256_loadu_si256((const __m256i *)p);
        __m256i y = _mm256_loadu_si256((const __m256i *)(p + length - 1));
        x = _mm256_cmpeq_epi8(_mm256_or_si256(x, fold), a);
        y = _mm256_cmpeq_epi8(_mm256_or_si256(y, fold), b);
        unsigned hits = (unsigned)_mm256_movemask_epi8(_mm256_and_si256(x, y));
        while (hits) {
            char *hit = p + __builtin_ctz(hits);
            if (!strncasecmp(hit, pattern, length)) return hit;
            if (++misses > 8 + (size_t)(p - start) / 32) return strcasestr(hit + 1, pattern);
            hits &= hits - 1;
        }
    }
    return strcasestr(p, pattern);
}
#endif

#ifdef COPS_JANSSON
static bool context_word(char c) {
    return isalnum((unsigned char)c) || c == '_';
}

/* Seek complete lines backwards in the small window retained for -C. */
static char *before_lines(char *base, char *p, long n) {
    while (n-- && p > base) {
        char *lf = memrchr(base, '\n', (size_t)(p - base - 1));
        p = lf ? lf + 1 : base;
    }
    return p;
}

static char *literal_line(char *line, long number, const char *path, bool context, bool hit,
                          bool first, struct text_window *w, struct output *out) {
    char *end = line + strcspn(line, "\n");
    bool lf = *end;
    *end = 0;
    if (w->recent) {
        if (!recent_add(w->recent, path, number, hit, line, end - line, 0, 0)) return NULL;
        w->last = number;
    } else if (!valid_utf8(line)) return NULL;
    else if (w->numbered) {
        at_row(out, number, line, hit, w->last, out->json);
        w->last = number;
    } else if (context) text_add_line(w, out, number, line, hit);
    else text_emit_match(out, path, number, line, first, 0);
    if (lf) *end = '\n';
    return end + lf;
}

struct search_position {
    long next, through, stop;
    size_t dropped;
};

#ifdef COPS_AVX2
/* Most blocks in a sparse search contain no candidates. Count line breaks
 * while ruling out the first/last byte pair. A possible match or NUL always
 * goes through the full reader, including any incomplete trailing line. */
__attribute__((target("avx2,popcnt")))
static bool skip_literal_block(const char *p, size_t n, const char *pattern, size_t last, long *next) {
    const __m256i a = _mm256_set1_epi8(*pattern), b = _mm256_set1_epi8(pattern[last]);
    const __m256i lf = _mm256_set1_epi8('\n'), zero = _mm256_setzero_si256();
    unsigned count = 0;
    size_t i = 0;
    for (; i + last + 32 <= n; i += 32) {
        __m256i x = _mm256_loadu_si256((const __m256i *)(p + i));
        __m256i y = _mm256_loadu_si256((const __m256i *)(p + i + last));
        __m256i pair = _mm256_and_si256(_mm256_cmpeq_epi8(x, a), _mm256_cmpeq_epi8(y, b));
        if (_mm256_movemask_epi8(_mm256_or_si256(pair, _mm256_cmpeq_epi8(x, zero)))) return false;
        count += (unsigned)__builtin_popcount((unsigned)_mm256_movemask_epi8(_mm256_cmpeq_epi8(x, lf)));
    }
    for (; i < n; ++i) {
        if (!p[i] || (p[i] == *pattern && i + last < n && p[i + last] == pattern[last])) return false;
        count += p[i] == '\n';
    }
    *next += count;
    return true;
}

/* Count matching lines when only the total is still needed. Adding hits
 * to the non-newline mask carries a one up to the next LF. A second hit
 * on the same line preserves that carry. An LF consumes it. */
__attribute__((target("avx2,popcnt")))
static long count_literal_lines(const char *data, size_t size, const struct search_options *o, size_t length) {
    __m256i needle[8], fold[8];
    for (size_t i = 0; i < length; ++i) {
        unsigned char c = (unsigned char)o->pattern[i];
        int mask = o->ignore_case && isalpha(c) ? 32 : 0;
        fold[i] = _mm256_set1_epi8(mask);
        needle[i] = _mm256_set1_epi8(c | mask);
    }
    const __m256i newline = _mm256_set1_epi8('\n');
    long count = 0;
    uint64_t carry = 0;
    unsigned candidates = 0;
    for (size_t i = 0; i < size; i += 32) {
        const char *p = data + i;
        char tail[64];
        if (size - i < 31 + length) {
            memset(tail, 0, sizeof(tail));
            memcpy(tail, p, size - i);
            p = tail;
        }
        __m256i v = _mm256_loadu_si256((const __m256i *)p);
        unsigned lf = (unsigned)_mm256_movemask_epi8(_mm256_cmpeq_epi8(v, newline));
        __m256i eq = _mm256_cmpeq_epi8(_mm256_or_si256(v, fold[0]), needle[0]);
        /* Prefer string search for sparse hits unless the first byte
         * alone would send it through many false matches. */
        if (i < 512) candidates += __builtin_popcount((unsigned)_mm256_movemask_epi8(eq));
        else if (i == 512 && count < 4 && candidates < 256) return -1;
        for (size_t k = 1; k < length; ++k) {
            v = _mm256_loadu_si256((const __m256i *)(p + k));
            eq = _mm256_and_si256(eq, _mm256_cmpeq_epi8(_mm256_or_si256(v, fold[k]), needle[k]));
        }
        unsigned hits = (unsigned)_mm256_movemask_epi8(eq);
        uint64_t sum = carry + ~lf + hits;
        count += __builtin_popcount((unsigned)sum & lf);
        carry = sum >> 32;
    }
    return count + (long)carry;
}
#endif

/* A non-ASCII neighbor needs ripgrep's Unicode word rules. */
static bool find_literal(const struct search_options *o, char *cursor, char *end, size_t length, char **match) {
#ifndef COPS_AVX2
    (void)end;
#endif
    char *p = cursor;
    for (;;) {
        if (!o->ignore_case) *match = strstr(p, o->pattern);
#ifdef COPS_AVX2
        else if (end - p >= 64 && __builtin_cpu_supports("avx2"))
            *match = folded_literal(p, end, o->pattern, length);
#endif
        else *match = strcasestr(p, o->pattern);
        if (!*match || !o->word) break;
        char left = *match == cursor ? 0 : (*match)[-1], right = (*match)[length];
        if ((unsigned char)left >= 128 || (unsigned char)right >= 128) return false;
        if (!context_word(left) && !context_word(right)) break;
        p = *match + 1;
    }
    return true;
}

/* Counted saves keep every match, including rows outside the displayed page. */
static bool save_match(struct local_save *save, const char *path, long number, char *line, bool first) {
    char *end = line + strcspn(line, "\n");
    char lf = *end;
    *end = 0;
    if (!valid_utf8(line)) return false;
    struct output *b = &save->buffer;
    append(b, "%s\n    {\n      \"path\": ", first ? "" : ",");
    write_json_string(b, path);
    append(b, ",\n      \"line\": %ld,\n      \"text\": ", number);
    write_json_string(b, line);
    append(b, "\n    }");
    *end = lf;
    return !b->overflow && (b->size < 65536 || save_flush(save));
}

/* Search whole blocks, counting omitted lines in bulk unless saving. */
static bool literal_block(const struct search_options *o, const char *path, char *base, char *cursor,
                          char *end, struct search_position *pos, long *count,
                          struct text_window *w, struct output *out) {
    size_t length = strlen(o->pattern);
#ifdef COPS_AVX2
    if (!o->save && (!o->limit || *count - o->skip >= o->limit) && !o->context && !o->word && !o->paths_only &&
        !w->numbered && length <= 8 && end - cursor >= 4096 &&
        __builtin_cpu_supports("avx2") && __builtin_cpu_supports("popcnt")) {
        long hits = count_literal_lines(cursor, end - cursor, o, length);
        if (hits >= 0) {
            *count += hits < pos->stop - *count ? hits : pos->stop - *count;
            return true;
        }
    }
#endif
    while (cursor < end && !out->overflow) {
        char *match = NULL;
        if (*count < pos->stop && !find_literal(o, cursor, end, length, &match)) return false;
        if (o->paths_only) {
            if (match) ++*count;
            return true;
        }
        char *lf = match ? memrchr(cursor, '\n', (size_t)(match - cursor)) : NULL;
        char *line = !match ? end : lf ? lf + 1 : cursor;
        while (cursor < line && pos->next <= pos->through) {
            cursor = literal_line(cursor, pos->next++, path, true, false, false, w, out);
            if (!cursor) return false;
        }
        if (*count >= pos->stop) break;
        pos->next += block_newlines(cursor, (size_t)(line - cursor));
        if (!match) break;
        if (*count == LONG_MAX) return false;
        ++*count;
        if (o->save && !save_match(o->save, path, pos->next, line, *count == 1)) return false;
        if (*count <= o->skip || *count - o->skip > o->limit || o->locations) {
            if (o->locations && *count > o->skip && *count - o->skip <= o->limit &&
                !text_location(w, out, path, pos->next, o)) return false;
            if (pos->next <= pos->through) {
                cursor = literal_line(line, pos->next, path, true, false, false, w, out);
                if (!cursor) return false;
            } else {
                char *next = memchr(match, '\n', (size_t)(end - match));
                cursor = next ? next + 1 : end;
            }
            ++pos->next;
            continue;
        }
        if (!w->numbered && !w->recent && !text_path(w, out, path, o->paths_count == 1)) return false;
        if (o->context) {
            long start = pos->next > o->context ? pos->next - o->context : 1;
            if (w->first && start > w->last + 1) text_flush(w, out);
            if ((w->first || w->numbered || w->recent) && start <= w->last) start = w->last + 1;
            char *before = before_lines(base, line, pos->next - start);
            for (long n = start; n < pos->next; ++n) {
                if (before >= line) return false;
                before = literal_line(before, n, path, true, false, false, w, out);
                if (!before) return false;
            }
        }
        bool first = *count - o->skip == 1;
        if (o->window) {
            char *next = memchr(match, '\n', (size_t)(end - match));
            char *stop = next ? next : end;
            size_t dropped = line == base ? pos->dropped : 0;
            if (w->recent) {
                if (!recent_add(w->recent, path, pos->next, true, line, stop - line, match - line, dropped))
                    return false;
            } else if (!match_window(out, path, pos->next, line, stop - line, match - line,
                                     dropped, o->window, first)) return false;
            cursor = next ? next + 1 : end;
        } else {
            cursor = literal_line(line, pos->next, path, o->context != 0, true, first, w, out);
            if (!cursor) return false;
        }
        pos->through = pos->next++ + o->context;
    }
    return !out->overflow;
}

/* Count just the line breaks in the prefix if enough complete matches
 * are near EOF. Otherwise leave the stream at the start. */
static bool probe_suffix(FILE *f, const struct search_options *o, long want,
                         char *data, size_t chunk, long *number) {
    struct stat st;
    if (fstat(fileno(f), &st) || st.st_size < (off_t)(2 * chunk)) return true;
    off_t prefix = st.st_size - (off_t)chunk;
    if (pread(fileno(f), data, chunk, prefix) != (ssize_t)chunk) return true;
    data[chunk] = 0;
    char *p = strchr(data, '\n');
    if (!p) return true;
    ++p;
    prefix += p - data;
    size_t length = strlen(o->pattern);
    for (long n = 0; n < want; ++n) {
        char *hit;
        if (!find_literal(o, p, data + chunk, length, &hit) || !hit) return true;
        if (n + 1 == want) break;
        p = strchr(hit, '\n');
        if (!p) return true;
        ++p;
    }
    bool first = true;
    while (prefix > 0) {
        size_t n = prefix < (off_t)chunk ? (size_t)prefix : chunk;
        if (fread(data, 1, n, f) != n || memchr(data, 0, n)) return false;
        if (first && (!memcmp(data, "\xef\xbb\xbf", 3) || (unsigned char)*data >= 0xfe)) return false;
        *number += block_newlines(data, n);
        first = false;
        prefix -= (off_t)n;
    }
    return true;
}

static bool literal_file(const struct search_options *o, const char *path, long *count,
                         struct text_window *w, struct output *out) {
    FILE *f = open_regular(path);
    if (!f) return false;
    if (o->save && !save_begin(o->save, o->dest, fileno(f))) {
        fclose(f);
        return false;
    }
    const size_t chunk = 65536;
    size_t capacity = chunk + 8192, used = 0, start = 0;
    char *data = malloc(capacity + 1);
    struct search_position pos = {.next = 1, .stop = search_stop(o)};
    if (o->paths_only) pos.stop = *count + 1;
    else if (o->per_file && o->per_file < pos.stop - *count) pos.stop = *count + o->per_file;
    bool ok = data != NULL, first = true, tail = false;
    if (ok && w->recent && w->recent->probe) {
        ok = probe_suffix(f, o, w->recent->probe, data, chunk, &pos.next);
        first = pos.next == 1;
    }
    bool skipped = !first;
    bool fragments = !o->save && !w->numbered && !o->context && !o->word && !o->ignore_case && o->window <= TEXT_LIMIT;
    while (ok && (*count < pos.stop || pos.next <= pos.through)) {
        if (capacity - used < chunk) {
            if (used > 1024 * 1024) {
                ok = false;
                break;
            }
            char *next = realloc(data, (capacity *= 2) + 1);
            if (!next) {
                ok = false;
                break;
            }
            data = next;
        }
        /* A nearby literal anchor in command 19 often fits in a single page.
         * Keep the full first block for rg's binary detection in command 10. */
        size_t got = fread(data + used, 1, first && w->numbered ? 4096 : chunk, f);
        data[used + got] = 0;
        if (ferror(f) || (first && !w->numbered &&
             (!strncmp(data, "\xef\xbb\xbf", 3) || (unsigned char)*data >= 0xfe))) {
            ok = false;
            break;
        }
        first = false;
        if (tail) {
            /* The first hit was already emitted. Resume after this row. */
            if (memchr(data, 0, got)) {
                ok = false;
                break;
            }
            char *next = memchr(data, '\n', got);
            if (!next) {
                if (feof(f)) break;
                continue;
            }
            got -= (size_t)(next + 1 - data);
            memmove(data, next + 1, got + 1);
            tail = false;
        }
        char *lf = memrchr(data + used, '\n', got);
        used += got;
        if (!lf && !feof(f)) {
            if (!fragments || used < chunk ||
                !(o->window || o->locations || o->paths_only || *count < o->skip ||
                  *count - o->skip >= o->limit)) continue;
            if (memchr(data, 0, used)) {
                ok = false;
                break;
            }
            /* Keep a possible split literal and enough complete UTF-8
             * characters on both sides. A hit needs no further matches. */
            size_t span = o->window ? 4 * ((size_t)o->window + 1) : 0;
            char *hit = strstr(data, o->pattern);
            size_t suffix = hit ? (size_t)(data + used - hit) : strlen(o->pattern) - 1;
            if (!hit || suffix < span) {
                size_t keep = span + suffix;
                pos.dropped += used - keep;
                memmove(data, data + used - keep, keep);
                used = keep;
                continue;
            }
            tail = true;
        }
        char *end = feof(f) || tail ? data + used : lf + 1;
        bool skip = false;
#ifdef COPS_AVX2
        if (used - start >= 4096 && !o->ignore_case && pos.next > pos.through &&
            __builtin_cpu_supports("avx2") && __builtin_cpu_supports("popcnt"))
            skip = skip_literal_block(data + start, used - start, o->pattern, strlen(o->pattern) - 1, &pos.next);
#endif
        if (!skip) {
            if (memchr(data + start, 0, used - start) ||
                (o->ignore_case && !ascii_bytes(data + start, used - start))) {
                ok = false;
                break;
            }
            char saved = *end;
            *end = 0;
            ok = literal_block(o, path, data, data + start, end, &pos, count, w, out);
            *end = saved;
        }
        if (!ok || feof(f)) break;
        pos.dropped = 0;
        /* Retain the preceding context and the incomplete last line. */
        char *keep = before_lines(data, end, o->context);
        start = (size_t)(end - keep);
        used -= (size_t)(keep - data);
        memmove(data, keep, used);
    }
    free(data);
    fclose(f);
    if (skipped && *count < w->recent->probe) return false;
    if (ok) text_flush(w, out);
    return ok;
}


/* rg --sort=path visits explicit files in operand order. */
static int literal_search(const struct search_options *o, struct output *out) {
    const char *pattern = o->pattern;
    size_t length = strlen(pattern);
    if (o->context > 256 || o->globs_count || o->hidden || !length || length > 256 ||
        !((o->word || o->ignore_case) ? ascii(pattern) : valid_utf8(pattern)) || strchr(pattern, '\n') ||
        (!o->fixed && strpbrk(pattern, ".\\^$*+?()[]{}|"))) return DEFER;
    struct text_window w = {.lines.capacity = 8192, .matches.capacity = 8192};
    struct recent_page recent __attribute__((cleanup(recent_free))) = {0};
    struct search_options scan;
    const struct search_options *request = o;
    if (o->tail) {
        if (!recent_begin(&recent, o, &scan)) return DEFER;
        if (!o->counted && !o->per_file && !o->paths_only && o->paths_count == 1)
            recent.probe = search_stop(o) + o->context;
        w.recent = &recent;
        o = &scan;
    }
    if (o->paths_only) begin_path_page(o, out);
    else text_begin(o, out);
    long count = 0;
    bool ok = true;
    for (size_t i = 0; ok && i < o->paths_count && count < search_stop(o); ++i) {
        const char *path = o->paths[i];
        long before = count;
        if (w.recent) w.last = 0;
        ok = strcmp(path, "-") && valid_utf8(path) && literal_file(o, path, &count, &w, out);
        if (ok && o->paths_only && before != count)
            ok = o->tail ? recent_add(&recent, path, 0, true, NULL, 0, 0, 0) : page_path(o, out, path, count);
    }
    free(w.lines.large);
    free(w.matches.large);
    if (ok && o->tail)
        ok = o->paths_only ? recent_paths(&recent, request, out)
                           : recent_emit(&recent, request, o->paths_count == 1, out, count);
    if (!ok) {
        free(out->large);
        *out = (struct output){0};
        return DEFER;
    }
    if (o->paths_only) return finish_path_page(request, out, count);
    int status = text_finish(request, out, count);
    if (!o->save) return status;
    /* A preview can still fall back to Python. Decide before committing. */
    if (!out->json && out->size + strlen(o->save->path) + 8 > TEXT_LIMIT) return DEFER;
    append(&o->save->buffer, "%s],\n  \"total\": %ld\n}\n", count ? "\n  " : "", count);
    return publish_projection(o->save, out, status);
}

static int search_matches(const struct search_options *o, struct output *out) {
    bool files = o->paths_count != 0;
    for (size_t i = 0; i < o->paths_count; ++i) {
        struct stat st;
        if (stat(o->paths[i], &st) || !(S_ISDIR(st.st_mode) || S_ISREG(st.st_mode))) return DEFER;
        if (!S_ISREG(st.st_mode)) files = false;
    }
    bool totals = !o->limit && !o->scope;
    static const char *const source_types[] = {SOURCE_TYPE_ARGS};
    const char *cmd[COUNT(o->paths) + 2 * COUNT(o->globs) + 24 + COUNT(source_types)] =
        {"rg", "--no-config", "--json", "--line-number", "-e", o->pattern};
    size_t n = 6;
    if (o->scope)
        for (size_t i = 0; i < COUNT(source_types); ++i) cmd[n++] = source_types[i];
    char context[32], per_file[32];
    if (o->per_file) {
        snprintf(per_file, sizeof(per_file), "%ld", o->per_file);
        cmd[n++] = "--max-count";
        cmd[n++] = per_file;
    }
    if (o->context && o->limit) {
        snprintf(context, sizeof(context), "%ld", o->context);
        cmd[n++] = "--context";
        cmd[n++] = context;
    }
    size_t sort_index = n++, stats_index = n;
    cmd[sort_index] = "--sort=path";
    if (totals && !files) cmd[n++] = "--stats";
    bool compact = !o->limit || o->context <= MAX_PRIOR_LINES;
    if (compact && !totals) {
        if (o->window) {
            cmd[n++] = "--column";
            cmd[n++] = "--field-match-separator=\\x00";
        }
        if (o->context) cmd[n++] = "--no-context-separator";
        cmd[n++] = "--no-heading";
        cmd[n++] = "--with-filename";
        cmd[n++] = "--color=never";
    }
    if (o->word) cmd[n++] = "--word-regexp";
    if (o->fixed) cmd[n++] = "--fixed-strings";
    if (o->ignore_case) cmd[n++] = "--ignore-case";
    n = search_scope_args(o, cmd, n);
    if (!o->paths_count) cmd[n] = ".";
    bool single = files && o->paths_count == 1;
    if (files) {
        int rc = literal_search(o, out);
        if (rc != DEFER) return rc;
    }
    if (compact) {
        cmd[2] = totals ? "--count" : "--null";
        if (totals) cmd[3] = "--no-filename";
        /* Sorting limits rg to one thread. Search in parallel first and put a
         * partial page in order. Repeat the search if more matches remain. */
        if (!o->counted && !o->tail && !files && o->paths_count <= 1) {
            struct search_options unordered = *o;
            unordered.unordered = true;
            cmd[sort_index] = cmd[1];
            int rc = text_search_stream(cmd, single, RG_COLUMNS, &unordered, out);
            if (rc != RETRY_JSON) return rc;
            free(out->large);
            *out = (struct output){0};
            cmd[sort_index] = "--sort=path";
        }
        enum rg_format format = totals ? (files ? RG_COUNTS : RG_STATS) : RG_COLUMNS;
        int rc = text_search_stream(cmd, single, format, o, out);
        if (rc != RETRY_JSON) return rc;
        free(out->large);
        *out = (struct output){0};
        cmd[2] = "--json";
        cmd[3] = "--line-number";
        if (format == RG_STATS)
            memmove(cmd + stats_index, cmd + stats_index + 1, sizeof(*cmd) * (COUNT(cmd) - stats_index - 1));
    }
    return text_search_stream(cmd, single, RG_JSON, o, out);
}

static int search_scopes(const struct search_options *o, struct output *out);
#endif

static int git_tree(char *data, size_t len, const char *match, bool json, struct output *out);

static int finish_path_page(const struct search_options *o, struct output *out, long found) {
    if (o->json) append(out, o->counted ? "],\"total\":%ld" : "]", found);
    else if (o->counted) {
        /* Reuse the path templates from command 13 on just the selected page. */
        struct output page = *out;
        *out = (struct output){.capacity = 8192};
        append(out, "%ld path%s\n", found, found == 1 ? "" : "s");
        int rc = git_tree(page.large ? page.large : page.bytes, page.size, NULL, false, out);
        free(page.large);
        if (rc) return rc;
    }
    if (o->limit && found - o->skip > o->limit)
        append(out, o->json ? ",\"next\":%ld" : "+ -s %ld\n", o->skip + o->limit);
    if (o->json) append(out, "}\n");
    return found > o->skip ? 0 : 1;
}

/* A few literal alternatives can share the file walk. Leave general regexes
 * and case folding to rg, and bound the work we do on each path. */
struct path_literals {
    const char *word[8];
    size_t count;
    char split[512];
};

static bool split_path_literals(const struct search_options *o, struct path_literals *set) {
    const char *pattern = o->pattern;
    if (o->ignore_case || strpbrk(pattern, ".\\^$*+?()[]{}\n\r") || !valid_utf8(pattern)) return false;
    if (!strchr(pattern, '|')) {
        set->word[set->count++] = pattern;
        return true;
    }
    if (strlen(pattern) >= sizeof(set->split)) return false;
    char *rest = strcpy(set->split, pattern);
    while (rest) {
        char *word = strsep(&rest, "|");
        if (!*word || set->count == COUNT(set->word)) return false;
        set->word[set->count++] = word;
    }
    return true;
}

static bool path_matches(const char *path, const struct path_literals *set) {
    for (size_t i = 0; i < set->count; ++i)
        if (strstr(path, set->word[i])) return true;
    return false;
}

/* Read complete paths across pipe boundaries. rg filters general regexes first. */
static int search_paths(int fd, const struct search_options *o, const struct path_literals *filter,
                        struct output *out, long *found) {
    char bytes[65536];
    size_t used = 0;
    bool live = filter || o->paths_only;
    int64_t deadline = clock_ms() + 30000;
    struct recent_page recent __attribute__((cleanup(recent_free))) = {0};
    if (o->tail && !recent_begin(&recent, o, NULL)) return DEFER;
    begin_path_page(o, out);
    const long stop = o->tail ? LONG_MAX : search_stop(o);
    while (*found < stop && !out->overflow) {
        if (used == sizeof(bytes)) return DEFER;
        if (live) {
            struct pollfd pipe = {fd, POLLIN, 0};
            int64_t left = deadline - clock_ms();
            if (left <= 0) return 124;
            int ready = poll(&pipe, 1, (int)left);
            if (ready < 0 && errno == EINTR) continue;
            if (ready <= 0) return ready ? DEFER : 124;
        }
        ssize_t n = read(fd, bytes + used, sizeof(bytes) - used);
        if (n < 0 && errno == EINTR) continue;
        if (n < 0 || (!n && used)) return DEFER;
        if (!n) break;
        used += (size_t)n;
        char *p = bytes, *end;
        while (*found < stop && (end = memchr(p, 0, bytes + used - p))) {
            if (*p && (!filter || path_matches(p, filter))) {
                if (*found == LONG_MAX) return DEFER;
                ++*found;
                if (o->tail) {
                    if (!recent_add(&recent, p, 0, true, NULL, 0, 0, 0)) return DEFER;
                } else if (!page_path(o, out, p, *found)) return DEFER;
            }
            p = end + 1;
        }
        used = (size_t)(bytes + used - p);
        memmove(bytes, p, used);
    }
    if (o->tail && !recent_paths(&recent, o, out)) return DEFER;
    if (out->overflow) return DEFER;
    return finish_path_page(o, out, *found);
}

/* Keep ripgrep's regex semantics and stop the walker at the global limit. */
static int search_files(const struct search_options *o, struct output *out) {
    const char *walk[COUNT(o->paths) + 2 * COUNT(o->globs) + 16] = {"rg", "--files", "--null", "--sort=path"};
    size_t flags = 4;
    if (o->paths_only) {
        walk[1] = "--files-with-matches";
        walk[flags++] = "--no-config";
        walk[flags++] = "-e";
        walk[flags++] = o->pattern;
        if (o->fixed) walk[flags++] = "--fixed-strings";
        if (o->word) walk[flags++] = "--word-regexp";
        if (o->ignore_case) walk[flags++] = "--ignore-case";
    }
    flags = search_scope_args(o, walk, flags);
    if (o->paths_only && !o->paths_count) walk[flags] = ".";
    char limit[32];
    snprintf(limit, sizeof(limit), "%ld", search_stop(o));
    /* A leading byte order mark belongs to the first filename. */
    const char *filter[16] = {"rg", "--no-config", "--encoding=none", "--null-data", "--no-heading",
                              "--no-filename", "--no-line-number", "--color", "never"};
    size_t n = 9;
    if (!o->counted) {
        filter[n++] = "--max-count";
        filter[n++] = limit;
    }
    filter[n++] = "-e";
    filter[n++] = o->pattern;
    if (o->ignore_case) filter[n++] = "-i";
    filter[n] = "-";
    int errors = capture_file(), pipefd[2];
    if (errors < 0) return DEFER;
    if (!capture_pipe(pipefd)) {
        close(errors);
        return DEFER;
    }
    pid_t child = capture_launch(walk, NULL, false, -1, pipefd[1], errors, NULL);
    close(pipefd[1]);
    int result = DEFER;
    if (child > 0) {
        long terminators = 0;
        struct path_literals words = {0};
        if (o->paths_only || split_path_literals(o, &words)) {
            result = search_paths(pipefd[0], o, o->paths_only ? NULL : &words, out, &terminators);
        } else {
            struct capture c;
            result = capture_argv_input(filter, NULL, false, 30000, pipefd[0], NULL, &c);
            if (result == 0) {
                result = c.status == 0 || c.status == 1 ? search_paths(c.out_fd, o, NULL, out, &terminators) : DEFER;
                capture_close(&c);
            }
        }
        close(pipefd[0]);
        bool cut = (!o->tail && terminators >= search_stop(o)) || result == DEFER || result == 124;
        if (cut) kill(child, result == 124 ? SIGKILL : SIGTERM);
        int status = 0;
        pid_t ended;
        do {
            ended = waitpid(child, &status, 0);
        } while (ended < 0 && errno == EINTR);
        struct stat st;
        if (result == 124) {
            free(out->large);
            *out = (struct output){0};
            result = capture_timeout(o->paths_only ? walk : filter, 30);
        } else if (ended != child || fstat(errors, &st) || st.st_size ||
                 !((WIFEXITED(status) && WEXITSTATUS(status) <= 1) ||
                   (cut && WIFSIGNALED(status) && (WTERMSIG(status) == SIGTERM || WTERMSIG(status) == SIGPIPE))))
            result = DEFER;
    } else close(pipefd[0]);
    close(errors);
    return result;
}

static int search_read(int id, int argc, char **argv, bool json, struct output *out) {
    struct search_options opts = {.limit = id == 10 ? 20 : 30, .json = json};
#ifdef COPS_JANSSON
    bool compressed = false;
    if (id == 10) opts.dest = save_tail(&argc, argv, &compressed);
#endif
    if (!search_options(argc, argv, &opts, id == 10, NULL)) return DEFER;
#ifdef COPS_JANSSON
    if (out->batched) {
        if (opts.dest || opts.json || opts.scope || !opts.paths_count) return DEFER;
        return literal_search(&opts, out);
    }
    if (opts.dest) {
        if (!opts.counted || !opts.paths_count || opts.context || opts.locations || opts.scope ||
            opts.paths_only || opts.window || opts.word || opts.ignore_case || opts.per_file)
            return DEFER;
        for (int i = 0; i < argc; ++i)
            if (!strcmp(argv[i], "--")) return DEFER;
        LOCAL_SAVE(saved, opts.dest, compressed);
        opts.save = saved;
        append(&saved->buffer, "{\n  \"matches\": [");
        return literal_search(&opts, out);
    }
    if (id == 10 && !opts.paths_only) return opts.scope ? search_scopes(&opts, out) : search_matches(&opts, out);
    if (opts.paths_only && opts.paths_count) {
        for (size_t i = 0; i < opts.paths_count; ++i) {
            struct stat st;
            if (stat(opts.paths[i], &st) || !S_ISREG(st.st_mode)) return search_files(&opts, out);
        }
        int rc = literal_search(&opts, out);
        if (rc != DEFER) return rc;
        free(out->large);
        *out = (struct output){0};
    }
#endif
    return search_files(&opts, out);
}
