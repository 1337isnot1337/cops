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

enum { HIT_SAMPLES = 4 };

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
            if (!lf) return false;  /* Let Python handle arbitrarily long lines. */
            size = (size_t)(lf + 1 - block);
        }
        char next = size < used ? block[size] : 0;
        block[size] = 0;
        if (!ascii_bytes(block, size) && !valid_utf8(block)) return false;
        /* Scan complete lines in bulk. A hit skips the rest of that row.
           Only locate and copy the samples that survive this block. */
        for (size_t j = 0; j < count; ++j) {
            struct hit_term *t = &terms[j];
            const char *found[HIT_SAMPLES], *p = block;
            size_t kept = 0, limit = (size_t)o->limit;
            while ((p = strstr(p, t->name))) {
                ++t->count;
                if (limit && (o->tail || t->count <= o->limit)) {
                    found[kept % limit] = p;
                    ++kept;
                }
                p = strchr(p, '\n');
                if (!p) break;
                ++p;
            }
            for (size_t k = kept > limit ? kept - limit : 0; k < kept; ++k) {
                const char *hit = found[k % limit];
                const char *lf = memrchr(block, '\n', (size_t)(hit - block));
                const char *start = lf ? lf + 1 : block;
                const char *end = strchr(hit, '\n');
                if (!end) end = block + size;
                if (end > start && end[-1] == '\r') --end;
                long line = number + block_newlines(block, (size_t)(start - block)) + 1;
                if (!recent_add(&t->page, o->paths[file], line, true, start,
                                o->locations ? 0 : (size_t)(end - start), file, 0)) return false;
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
            !strcmp(arg, "--bare") || !strncmp(arg, "--limit", 7)) continue;
        const char *p = arg + 1 + strspn(arg + 1, "tlb");
        if (*p != 'n' && (*p || p == arg + 1)) return DEFER;
    }
    enum { MAX_TERMS = 16 };
    if (json || !search_options(argc, argv, &o, true, &bare) || !o.paths_count || o.limit > HIT_SAMPLES ||
        !valid_utf8(o.pattern) || strpbrk(o.pattern, "\r\n") || strlen(o.pattern) > TEXT_LIMIT) return DEFER;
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
        if (gzip_path(path) || !valid_utf8(path) || !py_printable(path)) goto done;
        const char *key = path;
        while (!strncmp(key, "./", 2)) key += 2;
        /* Python handles mixed absolute/relative names and interior aliases. */
        if (o.paths_count > 1 && ((*path == '/') != (*o.paths[0] == '/') ||
            strstr(path, "//") || strstr(key, "/./"))) goto done;
        keys[i] = key;
        size_t j = 0;
        while (j < i && strcmp(keys[j], key)) ++j;
        if (j != i) continue;
        FILE *stream = open_regular(path);
        if (!stream) goto done;
        bool ok = hit_file(stream, &o, i, terms, count);
        fclose(stream);
        if (!ok) goto done;
    }
    struct recent_row *rows[MAX_TERMS * HIT_SAMPLES];
    size_t n = 0;
    status = 1;
    for (size_t i = 0; i < labels; ++i) {
        struct hit_term *t = order[i];
        if (i) append(out, " ");
        if (!bare) {
            if (strpbrk(t->name, " =\"") || !py_printable(t->name)) write_json_string(out, t->name);
            else append(out, "%s", t->name);
            append(out, "=");
        }
        append(out, "%ld", t->count);
        if (t->count) status = 0;
    }
    for (size_t i = 0; i < count; ++i)
        for (size_t j = 0; j < terms[i].page.count; ++j) rows[n++] = &terms[i].page.rows[j];
    qsort(rows, n, sizeof(*rows), hit_order);
    for (size_t i = 0; i < n; ++i) {
        struct recent_row *r = rows[i];
        bool first = !i || r->offset != rows[i - 1]->offset;
        if (!first && r->number == rows[i - 1]->number) continue;
        if (o.locations) {
            if (first) append(out, "\n%s", r->data);
            append(out, "%c%ld", first ? ':' : ',', r->number);
        } else {
            if (first && o.paths_count > 1) append(out, "\n%s", r->data);
            append(out, "\n%ld:%s", r->number, r->data + strlen(r->data) + 1);
        }
    }
    append(out, "\n");
done:
    for (size_t i = 0; i < count; ++i) recent_free(&terms[i].page);
    return status;
}
