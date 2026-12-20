#ifdef COPS_JANSSON
#include <jansson.h>

#ifdef COPS_YYJSON
static bool real_text(char text[48], double value);
#endif

/* Preserve Python's scalar types, ordering and separators. */
static bool render_value(struct output *out, json_t *v, bool dense, unsigned depth) {
    if (depth > 64 || out->overflow) return false;
    const char *sep = dense || out->pretty ? "," : ", ";
    switch (json_typeof(v)) {
    case JSON_OBJECT: {
        append(out, "{");
        const char *key;
        json_t *value;
        size_t i = 0;
        json_object_foreach(v, key, value) {
            if (i++) append(out, "%s", sep);
            if (out->pretty) append(out, "\n%*s", 2 * (int)(depth + 1), "");
            write_json_string(out, key);
            append(out, "%s", dense ? ":" : ": ");
            if (!render_value(out, value, dense, depth + 1)) return false;
        }
        if (out->pretty && i) append(out, "\n%*s", 2 * (int)depth, "");
        append(out, "}");
        break;
    }
    case JSON_ARRAY: {
        append(out, "[");
        size_t i;
        json_t *value;
        json_array_foreach(v, i, value) {
            if (i) append(out, "%s", sep);
            if (out->pretty) append(out, "\n%*s", 2 * (int)(depth + 1), "");
            if (!render_value(out, value, dense, depth + 1)) return false;
        }
        if (out->pretty && i) append(out, "\n%*s", 2 * (int)depth, "");
        append(out, "]");
        break;
    }
    case JSON_INTEGER:
        append(out, "%" JSON_INTEGER_FORMAT, json_integer_value(v));
        break;
#ifdef COPS_YYJSON
    case JSON_REAL: {
        char text[48];
        if (!real_text(text, json_real_value(v))) return false;
        append(out, "%s", text);
        break;
    }
#endif
    case JSON_STRING:
        if (strlen(json_string_value(v)) != json_string_length(v)) return false;
        write_json_string(out, json_string_value(v));
        break;
    case JSON_TRUE:
        append(out, "true");
        break;
    case JSON_FALSE:
        append(out, "false");
        break;
    case JSON_NULL:
        append(out, "null");
        break;
    default:
        return false;
    }
    return !out->overflow;
}

/* Reuse the compact result renderers, with clipping disabled, on the
 * selected data. Reformat only that small record, never the input file. */
static int save_projection(struct local_save *s, struct output *out, int status) {
    struct output *raw = &s->buffer;
    if (status == DEFER || out->overflow || raw->overflow || raw->size > 1024 * 1024) return DEFER;
    json_auto_t *doc = json_loadb(output_text(raw), raw->size, JSON_REJECT_DUPLICATES, NULL);
    if (!json_is_object(doc)) return DEFER;
    raw->size = 0;
    raw->pretty = true;
    if (!render_value(raw, doc, false, 0)) return DEFER;
    append(raw, "\n");
    return publish_projection(s, out, status);
}

static json_t *select_value(json_t *doc, const char *field) {
    const char *start = field;
    for (;;) {
        const char *end = strchr(start, '.');
        size_t size = end ? (size_t)(end - start) : strlen(start);
        if (json_is_object(doc))
            doc = json_object_getn(doc, start, size);
        else if (json_is_array(doc)) {
            if (!size || strspn(start, "0123456789") != size) return NULL;
            errno = 0;
            unsigned long index = strtoul(start, NULL, 10);
            if (errno) return NULL;
            doc = json_array_get(doc, index);
        } else
            return NULL;
        if (!doc || !end) return doc;
        start = end + 1;
    }
}

/* Use one open file across the streaming, projected and full readers.
 * Positional reads allow fallback without reopening a path that may change. */
struct document_input {
    int fd;
    size_t size;
};

static struct document_input document_open(const char *path) {
    struct stat st;
    int fd = log_fd(path, &st);
    if (fd >= 0 && st.st_size > 0 && st.st_size <= 32 * 1024 * 1024)
        return (struct document_input){fd, (size_t)st.st_size};
    if (fd >= 0) close(fd);
    return (struct document_input){.fd = -1};
}

static void document_close(struct document_input *input) {
    if (input->fd >= 0) close(input->fd);
}

#define DOCUMENT_INPUT(name, path) \
    struct document_input name __attribute__((cleanup(document_close))) = document_open(path)

static json_t *read_document(struct document_input input, struct timespec *modified) {
    if (input.fd < 0) return NULL;
    char local[4096];
    size_t size = input.size;
    char *bytes = size < sizeof(local) ? local : malloc(size + 1);
    struct stat st;
    json_t *doc = NULL;
    if (bytes && pread(input.fd, bytes, size + 1, 0) == (ssize_t)size &&
        (!modified || !fstat(input.fd, &st))) {
        doc = json_loadb(bytes, size, JSON_DECODE_ANY | JSON_ALLOW_NUL, NULL);
        if (modified) *modified = st.st_mtim;
    }
    if (bytes != local) free(bytes);
    return doc;
}

/* The display budget counts Unicode codepoints in compact JSON. A text
 * table instead clips the displayed cell, which may omit string quotes. */
static size_t prefix_bytes(const char *text, size_t limit) {
    const char *p = text;
    while (*p && limit--) {
        do ++p; while ((*p & 0xc0) == 0x80);
    }
    return (size_t)(p - text);
}

static json_t *json_preview(const char *text, size_t bytes, size_t chars) {
    return json_pack("{s:b,s:o,s:I}", "truncated", 1, "preview", json_stringn(text, bytes),
                     "total_chars", (json_int_t)chars);
}

static json_t *bounded_value(json_t *value, size_t limit) {
    struct output compact = {.capacity = 8192};
    json_t *result = NULL;
    if (render_value(&compact, value, true, 0)) {
        const char *text = compact.large ? compact.large : compact.bytes;
        size_t keep = compact.size > limit ? prefix_bytes(text, limit) : compact.size;
        result = text[keep] ? json_preview(text, keep, render_chars(text)) : json_incref(value);
    }
    free(compact.large);
    return result;
}

#include "projection.inc"

static int render_fields(struct output *out, const char *path, const char **fields, size_t count,
                         json_t *doc, bool projected, size_t limit) {
    bool json = out->json;
    struct output missing = {0};
    size_t selected = 0, absent = 0;
    if (json) {
        append(out, "{\"file\":");
        json_path(out, path);
        append(out, ",\"values\":{");
    }
    for (size_t i = 0; i < count; ++i) {
        const char *key = fields[i];
        json_t *v = projected ? json_object_get(doc, key) : select_value(doc, key);
        if (!v) {
            if (absent++) append(&missing, "%s", json ? "," : ", ");
            if (json)
                write_json_string(&missing, key);
            else
                append(&missing, "%s", key);
            continue;
        }
        bool duplicate = false;
        for (size_t j = 0; j < i; ++j)
            if (!strcmp(key, fields[j])) duplicate = true;
        if (duplicate) continue;
        json_auto_t *shown = limit ? bounded_value(v, limit) : json_incref(v);
        if (!shown) return DEFER;
        if (json) {
            if (selected) append(out, ",");
            write_json_string(out, key);
            append(out, ":");
        } else append(out, "%s: ", key);
        if (!render_value(out, shown, json, 0)) return DEFER;
        if (!json) append(out, "\n");
        ++selected;
    }
    if (json)
        append(out, "},\"missing\":[%s]}\n", missing.bytes);
    else if (absent)
        append(out, "Missing: %s\n", missing.bytes);
    if (missing.overflow) return DEFER;
    return absent ? 1 : 0;
}

static int json_get(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    bool compressed = false;
    const char *path = NULL, *fields[64], *dest = save_tail(&argc, argv, &compressed);
    size_t count = 0;
    long limit = 1600;
    bool fields_done = false;
    for (int i = 0; i < argc; ++i) {
        const char *chars = numeric_option(argc, argv, &i, 0, "--chars");
        if (chars) {
            if (count) fields_done = true;
            if (!positive(chars, &limit)) return DEFER;
        } else if (*argv[i] == '-')
            return DEFER;
        else if (!path)
            path = argv[i];
        else if (fields_done || count == COUNT(fields) || !ascii(argv[i]))
            return DEFER;
        else
            fields[count++] = argv[i];
    }
    if (!path || !simple_path(path) || !count) return DEFER;
    /* A save must check aliases against the original file, not its inflated copy. */
    if (dest && gzip_path(path)) return DEFER;
    DOCUMENT_INPUT(input, path);
    if (input.fd < 0) return DEFER;
    LOCAL_SAVE(saved, dest, compressed);
    if (dest && !save_begin(saved, dest, input.fd)) return DEFER;
    json_auto_t *doc = NULL;
    out->capacity = 8192;
    out->json = json;
#ifdef COPS_YYJSON
    struct field_query query = {.fields = fields, .count = count, .path = path, .limit = (size_t)limit,
                                .save = count == 1 && limit <= 1024 * 1024 ? saved : NULL,
                                .preview = {.limit = dest ? 0 : (size_t)limit}};
    doc = projected_fields(input, &query);
    if (query.streaming) {
        if (!doc) return DEFER;
        return publish_projection(saved, out, render_fields(out, path, fields, count, doc, true, 0));
    }
#endif
    bool projected = doc != NULL;
    if (!doc) doc = read_document(input, NULL);
    if (!doc) return DEFER;
    int status = render_fields(out, path, fields, count, doc, projected, projected && !dest ? 0 : (size_t)limit);
    if (!dest || status == DEFER) return status;
    saved->buffer.json = true;
    saved->buffer.pretty = false;
    if (render_fields(&saved->buffer, path, fields, count, doc, projected, 0) != status) return DEFER;
    return save_projection(saved, out, status);
}
#endif
