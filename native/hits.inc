/* One bounded ring per literal. The row offset records input file order. */
struct hit_term {
    const char *name;
    long count;
    struct recent_page page;
};

static int hit_order(const void *ap, const void *bp) {
    const struct recent_row *a = *(struct recent_row *const *)ap;
    const struct recent_row *b = *(struct recent_row *const *)bp;
    if (a->offset != b->offset) return a->offset < b->offset ? -1 : 1;
    return (a->number > b->number) - (a->number < b->number);
}

enum { HIT_SAMPLES = 4, HIT_LOCATIONS = 64, MAX_TERMS = 16, HIT_SPAN = 1024 };

struct hit_span {
    size_t start, end;
    char text[HIT_SPAN];
};

/* Share the build interpreter's generated Unicode casefold exclusions. */
static bool simple_casefold(const char *text, const unsigned *special, size_t count);

static char *find_term(const struct search_options *o, char *p, char *end, const char *name) {
    if (!o->ignore_case) return strstr(p, name);
#ifdef COPS_AVX2
    if (end - p >= 64 && __builtin_cpu_supports("avx2")) return folded_literal(p, end, name, strlen(name));
#else
    (void)end;
#endif
    return strcasestr(p, name);
}

/* The next chunk only needs the longest possible window of the current
 * line. Keep each complete first hit even if the line runs for gigabytes.
 * Byte offsets are character offsets here. Python handles Unicode. */
static bool hit_windows(FILE *stream, const struct search_options *o, size_t file,
                        struct hit_term *terms, size_t count, long number) {
    char block[65537], row[MAX_TERMS * (HIT_SPAN + 3) + 3];
    struct hit_span spans[MAX_TERMS] = {0}, *ordered[MAX_TERMS];
    size_t width[MAX_TERMS], radius = o->limit ? (size_t)o->window : 0;
    size_t overlap = 0, pending = 0;
    for (size_t j = 0; j < count; ++j) {
        width[j] = strlen(terms[j].name);
        if (radius > HIT_SPAN / 2 || 2 * radius + width[j] > HIT_SPAN) return false;
        if (2 * radius + width[j] > overlap) overlap = 2 * radius + width[j];
        if (radius && (o->tail || terms[j].count < o->limit)) ++pending;
    }
    size_t carry = 0, base = 0, found = 0;
    while (!feof(stream)) {
        size_t n = fread(block + carry, 1, sizeof(block) - 1 - carry, stream);
        if (ferror(stream) || memchr(block + carry, 0, n) || !ascii_bytes(block + carry, n)) return false;
        char *end = block + carry + n;
        *end = 0;
        carry = 0;
        for (char *p = block; p < end;) {
            char *lf = strchr(p, '\n');
            bool complete = lf || feof(stream);
            size_t size = (size_t)((lf ? lf : end) - p);
            if (complete && size && p[size - 1] == '\r') --size;
            p[size] = 0;
            for (size_t j = 0; j < count && found < count; ++j) {
                struct hit_span *s = &spans[j];
                if (s->end) continue;
                const char *hit = find_term(o, p, p + size, terms[j].name);
                if (!hit) continue;
                if (!pending) {  /* Counts only, or every sample page is full. */
                    s->end = 1;
                    ordered[found++] = s;
                    continue;
                }
                size_t pos = (size_t)(hit - p), right = pos + width[j] + radius;
                if (!complete && right >= size) continue;  /* More context or a final CR. */
                size_t left = pos > radius ? pos - radius : 0;
                if (right > size) right = size;
                s->start = base + left;
                s->end = base + right;
                memcpy(s->text, p + left, right - left);
                size_t k = found++;
                while (k && ordered[k - 1]->start > s->start) {
                    ordered[k] = ordered[k - 1];
                    --k;
                }
                ordered[k] = s;
            }
            if (!complete) {
                carry = size < overlap ? size : overlap;
                base += size - carry;
                memmove(block, end - carry, carry);
                break;
            }
            ++number;
            size_t stop = 0, used = 0;
            for (size_t k = 0; pending && k < found; ++k) {
                struct hit_span *s = ordered[k];
                if (s->end <= stop) continue;
                if (s->start > stop) {
                    memcpy(row + used, "…", 3);
                    used += 3;
                    stop = s->start;
                }
                memcpy(row + used, s->text + (stop - s->start), s->end - stop);
                used += s->end - stop;
                stop = s->end;
            }
            if (used && stop < base + size) {
                memcpy(row + used, "…", 3);
                used += 3;
            }
            for (size_t k = 0; k < found; ++k) {
                struct hit_term *t = &terms[ordered[k] - spans];
                ordered[k]->end = 0;
                ++t->count;
                if (pending && !o->tail && t->count == o->limit) --pending;
                if (o->limit && (o->tail || t->count <= o->limit) &&
                    !recent_add(&t->page, o->paths[file], number, true, row, used, file, 0)) return false;
            }
            base = found = 0;
            p = lf ? lf + 1 : end;
        }
    }
    return true;
}

static bool hit_file(FILE *stream, const struct search_options *o, size_t file,
                     struct hit_term *terms, size_t count) {
    char block[65537];
    size_t used = 0;
    long number = 0;
    while (!feof(stream)) {
        size_t n = fread(block + used, 1, sizeof(block) - 1 - used, stream);
        if (ferror(stream) || memchr(block + used, 0, n)) return false;
        used += n;
        size_t size = used;
        if (!feof(stream)) {
            const char *lf = memrchr(block, '\n', used);
            if (!lf) {
                /* A count or location needs no full row. Resume at the
                 * start of this line with the bounded window scanner. */
                return (!o->limit || o->locations) && !fseek(stream, -(long)used, SEEK_CUR) &&
                       hit_windows(stream, o, file, terms, count, number);
            }
            size = (size_t)(lf + 1 - block);
        }
        char next = size < used ? block[size] : 0;
        block[size] = 0;
        /* Python handles folds that yield ASCII, including expansions such as ß to ss. */
        if (!ascii_bytes(block, size)) {
            if (o->ignore_case ? !simple_casefold(block, fold_special, COUNT(fold_special)) : !valid_utf8(block))
                return false;
        }
        /* Scan complete lines in bulk. A hit skips the rest of that row.
           Only locate and copy the samples that survive this block. */
        for (size_t j = 0; j < count; ++j) {
            struct hit_term *t = &terms[j];
            const char *found[HIT_LOCATIONS];
            char *p = block;
            size_t kept = 0, limit = (size_t)o->limit;
            while ((p = find_term(o, p, block + size, t->name))) {
                ++t->count;
                if (limit && (o->tail || t->count <= o->limit)) {
                    found[kept % limit] = p;
                    ++kept;
                }
                p = strchr(p, '\n');
                if (!p) break;
                ++p;
            }
            /* The retained hits are in input order even if the ring
             * wrapped. Count each newline at most once per term. */
            const char *cursor = block;
            long line = number + 1;
            for (size_t k = kept > limit ? kept - limit : 0; k < kept; ++k) {
                const char *hit = found[k % limit];
                line += block_newlines(cursor, (size_t)(hit - cursor));
                cursor = hit;
                const char *start = hit, *end = hit;
                if (!o->locations) {
                    const char *lf = memrchr(block, '\n', (size_t)(hit - block));
                    start = lf ? lf + 1 : block;
                    end = strchr(hit, '\n');
                    if (!end) end = block + size;
                    if (end > start && end[-1] == '\r') --end;
                }
                if (!recent_add(&t->page, o->paths[file], line, true, start,
                                (size_t)(end - start), file, 0)) return false;
            }
        }
        if (o->limit) number += block_newlines(block, size);
        used -= size;
        block[size] = next;
        memmove(block, block + size, used);
    }
    return true;
}

static int hits_read(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    struct search_options o = {.limit = 1};
    bool bare = false;
    /* Only share the subset of match's options that hits accepts. */
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (*arg != '-' || !strcmp(arg, "--tail") || !strcmp(arg, "--locations") ||
            !strcmp(arg, "--ranges") || !strcmp(arg, "--bare") || !strcmp(arg, "--ignore-case") ||
            !strncmp(arg, "--limit", 7) || !strncmp(arg, "--window", 8)) continue;
        const char *p = arg + 1 + strspn(arg + 1, "itlLb");
        if (*p != 'n' && *p != 'W' && (*p || p == arg + 1)) return DEFER;
    }
    if (!search_options(argc, argv, &o, true, &bare) || !o.paths_count ||
        o.limit > (o.locations ? HIT_LOCATIONS : HIT_SAMPLES) ||
        (o.ignore_case ? !ascii(o.pattern) : !valid_utf8(o.pattern)) ||
        strpbrk(o.pattern, "\r\n") || strlen(o.pattern) > TEXT_LIMIT) return DEFER;
    if (json) bare = false;  /* JSON always has one count per distinct key. */
    char words[TEXT_LIMIT + 1], *next = strcpy(words, o.pattern);
    struct hit_term terms[MAX_TERMS] = {0}, *order[MAX_TERMS];
    size_t count = 0, labels = 0;
    while (next) {
        char *name = strsep(&next, ",");
        if (!*name) return DEFER;
        size_t i = 0;
        while (i < count && strcmp(name, terms[i].name)) ++i;
        /* Bare counts preserve repeated positions but each term is scanned once. */
        if (bare || i == count) {
            if (labels == COUNT(order)) return DEFER;
            order[labels++] = &terms[i];
        }
        if (i == count) terms[count++].name = name;
    }
    int status = DEFER;
    if (o.limit)
        for (size_t i = 0; i < count; ++i)
            if (!recent_begin(&terms[i].page, &o, NULL)) goto done;
    const char *keys[COUNT(o.paths)];
    for (size_t i = 0; i < o.paths_count; ++i) {
        const char *path = o.paths[i];
        if (!valid_utf8(path) || !py_printable(path)) goto done;
        const char *key = path;
        while (!strncmp(key, "./", 2)) key += 2;
        /* Python handles mixed absolute/relative names and interior aliases. */
        if (o.paths_count > 1 && ((*path == '/') != (*o.paths[0] == '/') ||
            strstr(path, "//") || strstr(key, "/./"))) goto done;
        keys[i] = key;
        size_t j = 0;
        while (j < i && strcmp(keys[j], key)) ++j;
        if (j != i) continue;
        FILE *stream = open_log_input(path);
        if (!stream) goto done;
        bool ok = o.window ? hit_windows(stream, &o, i, terms, count, 0) : hit_file(stream, &o, i, terms, count);
        fclose(stream);
        if (!ok) goto done;
    }
    struct recent_row *rows[MAX_TERMS * HIT_LOCATIONS];
    size_t n = 0;
    status = 1;
    out->capacity = 8192;
    out->json = json;
    if (json) append(out, "{\"counts\":{");
    for (size_t i = 0; i < labels; ++i) {
        struct hit_term *t = order[i];
        if (i) append(out, json ? "," : " ");
        if (!bare) {
            if (json || strpbrk(t->name, " =\"") || !py_printable(t->name)) write_json_string(out, t->name);
            else append(out, "%s", t->name);
            append(out, json ? ":" : "=");
        }
        append(out, "%ld", t->count);
        if (t->count) status = 0;
    }
    for (size_t i = 0; i < count; ++i)
        for (size_t j = 0; j < terms[i].page.count; ++j) rows[n++] = &terms[i].page.rows[j];
    qsort(rows, n, sizeof(*rows), hit_order);
    struct text_window locations = {0};
    if (json) append(out, o.locations ? "},\"locations\":[" : "},\"matches\":[");
    else if (o.locations && n) append(out, "\n");
    for (size_t i = 0; i < n; ++i) {
        struct recent_row *r = rows[i];
        bool first = !i || r->offset != rows[i - 1]->offset;
        if (!first && r->number == rows[i - 1]->number) continue;
        if (o.locations) {
            if (!text_location(&locations, out, r->data, r->number, &o)) {
                status = DEFER;
                goto done;
            }
        } else if (json) {
            text_emit_match(out, r->data, r->number, r->data + strlen(r->data) + 1, !i, 0);
        } else {
            if (first && o.paths_count > 1) append(out, "\n%s", r->data);
            append(out, "\n%ld:%s", r->number, r->data + strlen(r->data) + 1);
        }
    }
    if (o.ranges) text_flush(&locations, out);
    if (json && o.locations && n) append(out, "]}");
    append(out, json ? "]}\n" : "\n");
done:
    for (size_t i = 0; i < count; ++i) recent_free(&terms[i].page);
    return status;
}
