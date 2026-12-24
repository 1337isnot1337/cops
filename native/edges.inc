/* Share one bounded pass for 119 (input) and 53 -p (a child's output).
 * After the head, only the last tail rows can survive. Retain enough
 * bytes for one extra Unicode character to distinguish clipping. */
enum { EDGE_LINES = 32, EDGE_WIDTH = 160 };

struct edge_row {
    unsigned char text[4 * (EDGE_WIDTH + 1) + 1];
    size_t length;
};

struct edge_rows {
    size_t head, tail, width, used;
    uint64_t total;
    struct edge_row rows[EDGE_LINES];
};

static struct edge_row *edge_at(struct edge_rows *e, uint64_t i) {
    if (i < e->head) return &e->rows[i];
    return e->tail ? &e->rows[e->head + (i - e->head) % e->tail] : NULL;
}

/* Once the head is full, rows followed by a whole tail in the same block
 * cannot survive. Count them and resume at the first of the last tail rows,
 * which refill every slot. Return 0 if the block is too short to skip. */
static size_t edge_skip(struct edge_rows *e, const char *data, size_t size) {
    const char *lf = data + size;
    for (size_t i = 0; i <= e->tail; ++i)
        if (!(lf = memrchr(data, '\n', (size_t)(lf - data)))) return 0;
    size = (size_t)(lf - data) + 1;
    e->total += block_newlines(data, size);
    e->used = 0;
    return size;
}

static void edge_feed(struct edge_rows *e, const char *data, size_t size) {
    bool skip = size >= 4096;
    while (size) {
        if (skip && e->total >= e->head) {
            skip = false;
            size_t n = edge_skip(e, data, size);
            data += n;
            size -= n;
            continue;
        }
        const char *lf = memchr(data, '\n', size);
        size_t n = lf ? (size_t)(lf - data) : size;
        size_t room = 4 * (e->width + 1) - e->used;
        size_t take = n < room ? n : room;
        struct edge_row *row = edge_at(e, e->total);
        if (row && take) memcpy(row->text + e->used, data, take);
        e->used += take;
        if (!lf) break;
        if (row) row->length = e->used;
        ++e->total;
        e->used = 0;
        size -= n + 1;
        data = lf + 1;
    }
}

/* Python replaces each invalid UTF-8 sequence with one U+FFFD. Stop at
 * the first byte that cannot belong to the sequence, including overlongs. */
static const unsigned char *replacement_end(const unsigned char *start) {
    unsigned a = *start;
    const unsigned char *p = start + 1;
    if (a >= 0xe0 && a <= 0xf4 && (*p & 0xc0) == 0x80 &&
        !(a == 0xe0 && *p < 0xa0) && !(a == 0xed && *p >= 0xa0) &&
        !(a == 0xf0 && *p < 0x90) && !(a == 0xf4 && *p >= 0x90)) {
        ++p;
        if (a >= 0xf0 && (*p & 0xc0) == 0x80) ++p;
    }
    return p;
}

static bool edge_print(struct edge_rows *e, struct output *out, bool check) {
    bool clipped = false;
    if (e->used) {
        struct edge_row *last = edge_at(e, e->total++);
        if (last) {
            last->length = e->used;
            clipped = last->text[e->used - 1] == '\r';
        }
    }
    for (uint64_t i = 0; i < e->total; ++i) {
        if (i == e->head && e->total > e->head + e->tail) {
            uint64_t gap = e->total - e->head - e->tail;
            append(out, "... %" PRIu64 " more\n", gap);
            clipped = true;
            i += gap;
            if (i == e->total) break;
        }
        struct edge_row *row = edge_at(e, i);
        unsigned char *end = row->text + row->length;
        if (check && end > row->text && end[-1] == '\r') --end;
        *end = 0;
        const unsigned char *p = row->text, *run = p;
        for (size_t n = 0; n < e->width && p < end; ++n) {
            const unsigned char *start = p;
            unsigned c = path_point(&p);
            if (c < 0xdc80 || c > 0xdcff) continue;
            append_bytes(out, (const char *)run, (size_t)(start - run));
            if (check) {
                p = replacement_end(start);
                append_bytes(out, "\xef\xbf\xbd", 3);
                clipped = true;
            } else {
                append(out, "\\u%04x", c);
            }
            run = p;
        }
        if (p < end) clipped = true;
        if (end - p == 1 && *p == '\r') ++p;
        append_bytes(out, (const char *)run, (size_t)(p - run));
        if (p < end) append(out, "…");
        append(out, "\n");
    }
    return clipped;
}

static int peek(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (json) return DEFER;
    long head = 3, tail = 3, width = EDGE_WIDTH;
    int first = 0;
    while (first < argc && argv[first][0] == '-') {
        if (!strcmp(argv[first], "--")) { ++first; break; }
        long *target = &head;
        const char *value = numeric_option(argc, argv, &first, 'n', "--head");
        if (!value) {
            target = &tail;
            value = numeric_option(argc, argv, &first, 't', "--tail");
        }
        if (!value) {
            target = &width;
            value = numeric_option(argc, argv, &first, 'W', "--width");
        }
        if (!value) return DEFER;
        if (!strcmp(value, "0") && target != &width) *target = 0;
        else if (!positive(value, target)) return DEFER;
        ++first;
    }
    if (head > EDGE_LINES || tail > EDGE_LINES - head || width > EDGE_WIDTH) return DEFER;
    bool pipe = first == argc;
    if (pipe && isatty(STDIN_FILENO)) return DEFER;
    for (int i = first; i < argc; ++i)
        if (!simple_path(argv[i]) || !py_printable(argv[i])) return DEFER;

    out->capacity = 16384;
    out->no_retry = pipe;
    struct edge_rows e = {.head = head, .tail = tail, .width = width};
    char block[65536];
    int i = first;
    do {
        FILE *file = pipe ? stdin : open_log_input(argv[i]);
        if (!file) return DEFER;
        e.used = e.total = 0;
        size_t n;
        while ((n = fread(block, 1, sizeof(block), file))) edge_feed(&e, block, n);
        bool failed = ferror(file);
        if (!pipe) fclose(file);
        if (failed && pipe) {
            fputs("cops: cannot read standard input\n", stderr);
            return 2;
        }
        if (failed) return DEFER;
        if (argc - first > 1) append(out, "%s\n", argv[i]);
        edge_print(&e, out, false);
    } while (++i < argc && !out->overflow);
    return 0;
}
