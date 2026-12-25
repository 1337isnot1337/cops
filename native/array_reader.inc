/* Validate batches of complete values. Only the outer array and optional
 * containing object use this cursor. yyjson owns strings, numbers and nested
 * syntax. Unusual layouts fall through to the existing document reader. */
struct array_input {
    struct document_input file;
    size_t first, end, remaining;
    char data[65536];
};

static bool array_fill(struct array_input *r) {
    size_t used = r->end - r->first;
    size_t size = sizeof(r->data) - used;
    if (size > r->remaining) size = r->remaining;
    if (used) memmove(r->data, r->data + r->first, used);
    off_t offset = (off_t)(r->file.size - r->remaining);
    if (pread(r->file.fd, r->data + used, size, offset) != (ssize_t)size) return false;
    r->first = 0;
    r->end = used + size;
    r->remaining -= size;
    return true;
}

static int array_next(struct array_input *r) {
    for (;;) {
        if (r->first == r->end) {
            if (!r->remaining) return EOF;
            if (!array_fill(r)) return -2;
        }
        unsigned char c = r->data[r->first];
        if (c != ' ' && c != '\t' && c != '\n' && c != '\r') return c;
        ++r->first;
    }
}

static bool array_take(struct array_input *r, char c) {
    if (array_next(r) != c) return false;
    ++r->first;
    return true;
}

static yyjson_doc *array_value(struct array_input *r, unsigned depth) {
    if (array_next(r) < 0) return NULL;
    /* A short non-mutating parse keeps the copied prefix small. Always
     * require a following byte, as a number can straddle a buffer boundary. */
    for (size_t n = 256; n <= sizeof(r->data); n *= 4) {
        if (r->end - r->first < n && r->remaining && !array_fill(r)) return NULL;
        size_t len = r->end - r->first;
        if (len > n) len = n;
        yyjson_doc *doc = projection_read(r->data + r->first, len,
                                          YYJSON_READ_STOP_WHEN_DONE | YYJSON_READ_BIGNUM_AS_RAW, NULL, NULL);
        if (doc && yyjson_doc_get_read_size(doc) < len) {
            if (!projection_supported(yyjson_doc_get_root(doc), depth)) {
                yyjson_doc_free(doc);
                return NULL;
            }
            r->first += yyjson_doc_get_read_size(doc);
            return doc;
        }
        yyjson_doc_free(doc);
        if (len < n) break;
    }
    return NULL;
}

/* Find a boundary, leaving all syntax checks to yyjson. A run may end
 * inside a string, escape or nested object. Retain that suffix for the
 * next read. Empty continuations would accept a trailing comma. */
static size_t array_cut(const char *p, size_t len) {
    size_t cut = 0, depth = 0;
    bool quote = false;
    for (size_t i = 1; i < len; ++i) {
        char ch = p[i];
        if (quote) {
            if (ch == '\\') ++i;
            else if (ch == '"') quote = false;
        } else if (ch == '"') quote = true;
        else if (ch == '[' || ch == '{') ++depth;
        else if (ch == ']' || ch == '}') {
            if (!depth) return ch == ']' ? i : 0;
            --depth;
        } else if (!depth && ch == ',') cut = i;
    }
    return cut;
}

/* Prefer a comma between two values of the same form. This only suggests
 * a split. The parser must accept the entire batch including both brackets.
 * Records often contain lists of objects. Prefer the first record's leading
 * key and spacing, limiting extra work for heterogeneous arrays. */
static size_t array_guess(const char *p, size_t len) {
    size_t begin = 1;
    while (begin < len && isspace((unsigned char)p[begin])) ++begin;
    if (begin == len) return len;
    char open = p[begin], close = open == '{' ? '}' : open == '[' ? ']' : open == '"' ? '"' : 0;
    size_t same = 1, guess = len, candidates = 0;
    if (open == '{') {
        const char *key = memchr(p + begin, '"', len - begin);
        const char *end = key ? memchr(key + 1, '"', len - (size_t)(key + 1 - p)) : NULL;
        if (end) same = (size_t)(end + 1 - p) - begin;
    }
    for (size_t i = len; i > begin;) {
        const char *comma = memrchr(p, ',', i);
        if (!comma) break;
        i = (size_t)(comma - p);
        if (!close) return i;
        if (guess < len && i < len / 2) break;
        size_t before = i, after = i + 1;
        while (before && isspace((unsigned char)p[before - 1])) --before;
        while (after < len && isspace((unsigned char)p[after])) ++after;
        if (before && p[before - 1] == close && after < len && p[after] == open) {
            if (same <= len - after && !memcmp(p + after, p + begin, same)) return i;
            if (guess == len) guess = i;
            if (++candidates == 32) break;
        }
    }
    return guess;
}

/* A top-level array is unnamed. For an object, each property yields a
 * value, or consecutive batches with the same key for an array. A visitor
 * retaining a batch takes ownership by clearing doc. */
struct array_part {
    yyjson_val *key;
    yyjson_doc *doc;
    size_t offset;
    bool last;
};
typedef bool (*array_visit)(void *, struct array_part *);

static bool array_emit(array_visit visit, void *context, struct array_part part) {
    bool ok = visit(context, &part);
    yyjson_doc_free(part.doc);
    return ok;
}

static bool array_items(struct array_input *r, yyjson_val *key, array_visit visit, void *context) {
    if (array_next(r) != '[') return false;
    size_t offset = 0;
    for (;;) {
        if (r->remaining && r->first && !array_fill(r)) return false;
        char *s = r->data + r->first;
        size_t len = r->end - r->first;
        size_t cut = r->remaining ? array_guess(s, len) : len;
        bool split = cut < len;
        s[0] = '[';
        if (split) s[cut] = ']';
        yyjson_doc *doc = projection_read(s, split ? cut + 1 : len,
                                         YYJSON_READ_STOP_WHEN_DONE | YYJSON_READ_BIGNUM_AS_RAW, NULL, NULL);
        if (split) s[cut] = ',';
        if (!doc && r->remaining) {
            cut = array_cut(s, len);
            if (!cut) return false;
            split = s[cut] == ',';
            s[cut] = ']';
            doc = projection_read(s, cut + 1, YYJSON_READ_BIGNUM_AS_RAW, NULL, NULL);
        }
        if (!doc) return false;
        size_t used = yyjson_doc_get_read_size(doc);
        bool done = !split || used <= cut;
        yyjson_val *array = yyjson_doc_get_root(doc);
        if ((!yyjson_arr_size(array) && !(offset == 0 && done)) || !projection_supported(array, key ? 1 : 0)) {
            yyjson_doc_free(doc);
            return false;
        }
        size_t n = yyjson_arr_size(array);
        if (!array_emit(visit, context, (struct array_part){key, doc, offset, done})) return false;
        offset += n;
        r->first += done ? used : cut;
        if (done) return true;
    }
}

static bool array_document(struct array_input *r, array_visit visit, void *context) {
    if (array_next(r) == '[') return array_items(r, NULL, visit, context);
    if (!array_take(r, '{')) return false;
    if (array_take(r, '}')) return true;
    do {
        if (array_next(r) != '"') return false;
        yyjson_doc *name = array_value(r, 1);
        if (!name) return false;
        yyjson_val *key = yyjson_doc_get_root(name);
        bool ok = array_take(r, ':');
        if (ok && array_next(r) == '[') ok = array_items(r, key, visit, context);
        else if (ok) {
            yyjson_doc *value = array_value(r, 1);
            ok = value && array_emit(visit, context, (struct array_part){key, value, 0, true});
        }
        yyjson_doc_free(name);
        if (!ok) return false;
    } while (array_take(r, ','));
    return array_take(r, '}');
}

enum { ARRAY_MIN_BYTES = 131072 };
static bool array_scan(struct document_input file, array_visit visit, void *context) {
    if (file.size < ARRAY_MIN_BYTES || !projection_load()) return false;
    struct array_input *r = malloc(sizeof(*r));
    bool ok = false;
    if (r) {
        r->file = file;
        r->first = r->end = 0;
        r->remaining = file.size;
        char more;
        ok = array_document(r, visit, context) && array_next(r) == EOF &&
             pread(file.fd, &more, 1, (off_t)file.size) == 0;
        free(r);
    }
    return ok;
}
