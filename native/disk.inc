/* Keep only the requested largest children. The root record and the
 * number of children are independent of the display limit. */
struct disk_entry {
    uintmax_t size;
    char *path;
};

struct disk_scan {
    const char *root;
    size_t root_length;
    struct disk_entry entries[128];
    size_t count, limit, total;
    uintmax_t allocated;
    bool has_root, failed;
    char *record;
    size_t used, capacity;
    char error[4801];
    size_t chars, bytes, last;
    unsigned char pending[4];
    size_t partial;
};

static void disk_record(struct disk_scan *s, const char *data, size_t len) {
    const char *p = data, *end = data + len;
    uintmax_t size = 0;
    while (p < end && *p >= '0' && *p <= '9') {
        unsigned digit = (unsigned)(*p++ - '0');
        if (size > (UINTMAX_MAX - digit) / 10) {
            s->failed = true;
            return;
        }
        size = size * 10 + digit;
    }
    if (p == data || p == end || *p++ != '\t') return;
    size_t length = (size_t)(end - p);
    if (length == s->root_length && !memcmp(s->root, p, length)) {
        if (!s->has_root) s->allocated = size;
        s->has_root = true;
        return;
    }
    ++s->total;
    if (s->count == s->limit && size <= s->entries[s->limit - 1].size) return;
    char *name = strndup(p, length);
    if (!name) {
        s->failed = true;
        return;
    }
    if (s->count == s->limit) free(s->entries[--s->count].path);
    /* Insert after ties, keeping du's original order. */
    size_t i = s->count++;
    while (i && s->entries[i - 1].size < size) {
        s->entries[i] = s->entries[i - 1];
        --i;
    }
    s->entries[i] = (struct disk_entry){size, name};
}

static void disk_records(void *context, const char *data, size_t size) {
    struct disk_scan *s = context;
    while (size && !s->failed) {
        const char *nul = memchr(data, 0, size);
        size_t length = nul ? (size_t)(nul - data) : size;
        if (s->used || !nul) {
            if (s->used + length > s->capacity) {
                s->capacity = 2 * (s->used + length);
                char *next = realloc(s->record, s->capacity);
                if (!next) {
                    s->failed = true;
                    return;
                }
                s->record = next;
            }
            memcpy(s->record + s->used, data, length);
            s->used += length;
            if (!nul) return;
            disk_record(s, s->record, s->used);
            s->used = 0;
        } else disk_record(s, data, length);
        size -= length + 1;
        data += length + 1;
    }
}

/* Match incremental UTF-8 decoding with replacement, lstrip, and the
 * first 1200 characters of the remaining diagnostic after rstrip. */
static void disk_message(struct disk_scan *s, const unsigned char *text, size_t length) {
    const unsigned char *p = text;
    unsigned c = path_point(&p);
    bool space = (c >= 9 && c <= 13) || (c >= 28 && c <= 32) || c == 0x85 || c == 0xa0 || c == 0x1680 ||
                 (c >= 0x2000 && c <= 0x200a) || c == 0x2028 || c == 0x2029 || c == 0x202f || c == 0x205f || c == 0x3000;
    if (space && !s->chars) return;
    if (s->chars < 1200) {
        memcpy(s->error + s->bytes, text, length);
        s->bytes += length;
        ++s->chars;
    } else if (!space) ++s->chars;
    if (!space) s->last = s->bytes;
}

static void disk_replacement(struct disk_scan *s) {
    disk_message(s, (const unsigned char *)"\xef\xbf\xbd", 3);
    s->partial = 0;
}

static void disk_errors(void *context, const char *data, size_t size) {
    struct disk_scan *s = context;
    for (size_t i = 0; i < size && s->chars <= 1200; ++i) {
        unsigned char c = (unsigned char)data[i];
        if (s->partial) {
            unsigned char a = s->pending[0];
            if ((c & 0xc0) != 0x80 || (s->partial == 1 &&
                ((a == 0xe0 && c < 0xa0) || (a == 0xed && c >= 0xa0) ||
                 (a == 0xf0 && c < 0x90) || (a == 0xf4 && c >= 0x90)))) {
                disk_replacement(s);
            } else {
                s->pending[s->partial++] = c;
                if (s->partial == (a < 0xe0 ? 2u : a < 0xf0 ? 3u : 4u)) {
                    disk_message(s, s->pending, s->partial);
                    s->partial = 0;
                }
                continue;
            }
        }
        if (c < 128) disk_message(s, &c, 1);
        else if (c < 0xc2 || c > 0xf4) disk_replacement(s);
        else s->pending[s->partial++] = c;
    }
}

static void disk_name(struct output *out, const char *name) {
    struct output quoted = {.capacity = 8192};
    write_json_string(&quoted, name);
    if (quoted.overflow) out->overflow = true;
    else render_path_bytes(out, quoted.large ? quoted.large : quoted.bytes, !out->json);
    free(quoted.large);
}

static int disk_children(struct output *out, const char *root, long limit, int timeout_ms) {
    const char *const argv[] = {"du", "-a", "-x", "-B1", "--max-depth=1", "--null", "--", root, NULL};
    struct disk_scan s = {.root = root, .root_length = strlen(root), .limit = (size_t)limit};
    if (s.limit > COUNT(s.entries)) return DEFER;
    struct capture_sink sink = {.context = &s, .out = disk_records, .err = disk_errors};
    struct capture cap;
    int rc = capture_c_stream(argv, timeout_ms, &sink, &cap);
    bool timeout = rc == 124;
    if (!rc && s.used) disk_record(&s, s.record, s.used);
    free(s.record);
    if (s.failed) rc = DEFER;
    if (rc == DEFER) goto done;
    if (timeout) {
        strcpy(s.error, "directory scan timed out; entries are partial");
        s.last = strlen(s.error);
    } else {
        if (s.partial) disk_replacement(&s);
        s.error[s.last] = 0;
        if (cap.status) rc = 2;
    }
    append(out, out->json ? ",\"allocated_bytes\":" : "Allocated bytes: ");
    if (s.has_root) append(out, "%ju", s.allocated);
    else append(out, out->json ? "null" : "None");
    if (out->json) append(out, ",\"entries\":[");
    else {
        append(out, "\n");
        if (s.last) {
            append(out, "Partial inspection: ");
            append_bytes(out, s.error, s.last);
            append(out, "\n");
        }
    }
    for (size_t i = 0; i < s.count && !out->overflow; ++i) {
        if (out->json) append(out, "%s{\"path\":", i ? "," : "");
        else append(out, "  %ju ", s.entries[i].size);
        disk_name(out, s.entries[i].path);
        if (out->json) append(out, ",\"allocated_bytes\":%ju}", s.entries[i].size);
        else append(out, "\n");
    }
    if (out->json) {
        append(out, "],\"entries_total\":%zu,\"complete\":%s,\"timed_out\":%s,\"error\":",
               s.total, rc ? "false" : "true", timeout ? "true" : "false");
        if (!s.last) append(out, "null");
        else {
            append(out, "\"");
            for (size_t i = 0; i < s.last;) {
                write_json_body(out, s.error + i);
                i += strlen(s.error + i) + 1;
                if (i <= s.last) append(out, "\\u0000");
            }
            append(out, "\"");
        }
    }
done:
    for (size_t i = 0; i < s.count; ++i) free(s.entries[i].path);
    return rc;
}
