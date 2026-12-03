#ifdef COPS_JANSSON
#include <jansson.h>

/* Preserve Python's scalar types, ordering and separators. Formatting of real numbers
 * and truncated values stays with the compatibility handler. */
static bool render_value(struct output *out, json_t *v, bool dense, unsigned depth) {
    if (depth > 64 || out->overflow) return false;
    const char *sep = dense ? "," : ", ";
    switch (json_typeof(v)) {
    case JSON_OBJECT: {
        append(out, "{");
        const char *key;
        json_t *value;
        size_t i = 0;
        json_object_foreach(v, key, value) {
            if (i++) append(out, "%s", sep);
            write_json_string(out, key);
            append(out, "%s", dense ? ":" : ": ");
            if (!render_value(out, value, dense, depth + 1)) return false;
        }
        append(out, "}");
        break;
    }
    case JSON_ARRAY: {
        append(out, "[");
        size_t i;
        json_t *value;
        json_array_foreach(v, i, value) {
            if (i) append(out, "%s", sep);
            if (!render_value(out, value, dense, depth + 1)) return false;
        }
        append(out, "]");
        break;
    }
    case JSON_INTEGER:
        append(out, "%" JSON_INTEGER_FORMAT, json_integer_value(v));
        break;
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

static json_t *read_document(const char *path, struct timespec *modified) {
    FILE *f = open_regular(path);
    if (!f) return NULL;
    struct stat st;
    json_t *doc = NULL;
    if (!fstat(fileno(f), &st) && st.st_size > 0 && st.st_size <= 32 * 1024 * 1024) {
        size_t size = (size_t)st.st_size;
        char *bytes = malloc(size);
        if (bytes && fread(bytes, 1, size, f) == size && fgetc(f) == EOF && !ferror(f) &&
            (!modified || !fstat(fileno(f), &st))) {
            doc = json_loadb(bytes, size, JSON_DECODE_ANY | JSON_ALLOW_NUL, NULL);
            if (modified) *modified = st.st_mtim;
        }
        free(bytes);
    }
    fclose(f);
    return doc;
}

static int json_get(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    const char *path = NULL, *fields[64];
    size_t count = 0;
    long limit = 1600;
    for (int i = 0; i < argc; ++i) {
        if (!strcmp(argv[i], "--chars")) {
            if (++i == argc || !positive(argv[i], &limit)) return DEFER;
        } else if (*argv[i] == '-')
            return DEFER;
        else if (!path)
            path = argv[i];
        else if (count == COUNT(fields) || !ascii(argv[i]))
            return DEFER;
        else
            fields[count++] = argv[i];
    }
    if (!path || !simple_path(path) || !count) return DEFER;
    json_t *doc = read_document(path, NULL);
    if (!doc) return DEFER;
    struct output missing = {0};
    size_t selected = 0, absent = 0;
    int status = 0;
    if (json) {
        append(out, "{\"file\":");
        json_path(out, path);
        append(out, ",\"values\":{");
    }
    for (size_t i = 0; i < count; ++i) {
        const char *key = fields[i];
        json_t *v = select_value(doc, key);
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
        struct output compact = {0};
        if (!render_value(&compact, v, true, 0) || compact.size > (size_t)limit) {
            status = DEFER;
            break;
        }
        if (json) {
            if (selected) append(out, ",");
            write_json_string(out, key);
            append(out, ":%s", compact.bytes);
        } else {
            append(out, "%s: ", key);
            if (!render_value(out, v, false, 0)) {
                status = DEFER;
                break;
            }
            append(out, "\n");
        }
        ++selected;
    }
    if (json)
        append(out, "},\"missing\":[%s]}\n", missing.bytes);
    else if (absent)
        append(out, "Missing: %s\n", missing.bytes);
    json_decref(doc);
    if (missing.overflow || status == DEFER) return DEFER;
    return absent ? 1 : 0;
}
#endif
