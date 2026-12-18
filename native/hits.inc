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

static bool hit_file(FILE *stream, const struct search_options *o, size_t file,
                     struct hit_term *terms, size_t count) {
    char block[65537];
    size_t used = 0;
    long number = 0;
    while (!feof(stream)) {
        size_t n = fread(block + used, 1, sizeof(block) - 1 - used, stream);
        if (ferror(stream) || memchr(block + used, 0, n)) return false;
        used += n;
        block[used] = 0;
        char *p = block;
        while (p < block + used) {
            char *lf = strchr(p, '\n');
            if (!lf && !feof(stream)) break;
            char *end = lf ? lf : block + used;
            if (end > p && end[-1] == '\r') --end;
            *end = 0;
            if (!valid_utf8(p)) return false;
            ++number;
            for (size_t j = 0; j < count; ++j) {
                struct hit_term *t = &terms[j];
                if (!strstr(p, t->name)) continue;
                ++t->count;
                if (o->limit && (o->tail || t->count <= o->limit) &&
                    !recent_add(&t->page, o->paths[file], number, true, p,
                                o->locations ? 0 : (size_t)(end - p), file, 0)) return false;
            }
            p = lf ? lf + 1 : block + used;
        }
        used -= (size_t)(p - block);
        if (used == sizeof(block) - 1) return false;
        memmove(block, p, used);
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
    enum { MAX_TERMS = 16, MAX_SAMPLES = 4 };
    if (json || !search_options(argc, argv, &o, true, &bare) || !o.paths_count || o.limit > MAX_SAMPLES ||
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
    struct recent_row *rows[MAX_TERMS * MAX_SAMPLES];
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
