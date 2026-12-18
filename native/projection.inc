#ifdef COPS_YYJSON
#include <dlfcn.h>
#include <yyjson.h>

/* For large inputs, validate once in a compact in-place document. Materialize
 * only the values the existing Jansson formatter will actually print. */
struct projection {
    char *bytes;
    yyjson_doc *doc;
};

static __typeof__(&yyjson_read_opts) projection_read;
static __typeof__(&yyjson_val_write_buf) projection_write;

static bool projection_load(void) {
    if (projection_read && projection_write) return true;
    void *lib = dlopen(YYJSON_PATH, RTLD_NOW | RTLD_LOCAL);
    if (!lib) return false;
    void *a = dlsym(lib, "yyjson_read_opts"), *b = dlsym(lib, "yyjson_val_write_buf");
    _Static_assert(sizeof(a) == sizeof(projection_read) && sizeof(b) == sizeof(projection_write),
                   "dlopen function pointer size");
    memcpy(&projection_read, &a, sizeof(a));
    memcpy(&projection_write, &b, sizeof(b));
    return projection_read && projection_write;
}

/* Keep the shortest round-trip digits from yyjson. Python uses scientific
 * notation outside [1e-4, 1e16), signed exponents and a .0 for fixed integral
 * values, including negative zero. */
static bool real_text(char text[48], double value) {
    yyjson_val number = {0};
    char raw[48], digits[48];
    if (!projection_load() || !yyjson_set_real(&number, value)) return false;
    size_t length = projection_write(raw, sizeof(raw), &number, 0, NULL);
    if (!length) return false;
    double magnitude = value < 0 ? -value : value;
    if ((magnitude == 0 || (magnitude >= 1e-4 && magnitude < 1e16)) &&
        memchr(raw, '.', length) && !memchr(raw, 'e', length) && !memchr(raw, 'E', length)) {
        memcpy(text, raw, length + 1);
        return true;
    }
    char *p = raw;
    if (*p == '-') *text++ = *p++;
    int point = 0, n = 0;
    bool fraction = false;
    for (; *p && *p != 'e' && *p != 'E'; ++p) {
        if (*p == '.') {
            fraction = true;
            continue;
        }
        if (!isdigit((unsigned char)*p)) return false;
        if (!fraction) ++point;
        if (!n && *p == '0') --point;
        else digits[n++] = *p;
    }
    if (*p) point += (int)strtol(p + 1, NULL, 10);
    while (n && digits[n - 1] == '0') --n;
    if (n > 17) return false;
    if (!n) {
        strcpy(text, "0.0");
    } else if (point <= -4 || point > 16) {
        *text++ = digits[0];
        if (n > 1) {
            *text++ = '.';
            memcpy(text, digits + 1, (size_t)n - 1);
            text += n - 1;
        }
        snprintf(text, 16, "e%+03d", point - 1);
    } else {
        if (point <= 0) *text++ = '0';
        for (int i = point < 0 ? point : 0; i < n || i < point; ++i) {
            if (i == point) *text++ = '.';
            *text++ = i < 0 || i >= n ? '0' : digits[i];
        }
        strcpy(text, point >= n ? ".0" : "");
    }
    return true;
}

static bool projection_scalar(char text[48], yyjson_val *v) {
    if (yyjson_is_real(v)) return real_text(text, yyjson_get_real(v));
    return !yyjson_is_raw(v) && projection_write(text, 48, v, 0, NULL) != 0;
}

static void projection_close(struct projection *p) {
    yyjson_doc_free(p->doc);
    free(p->bytes);
}

/* yyjson can handle arbitrarily deep input. Defer unusual nesting and
 * oversized numbers to the existing readers, even in unselected fields. */
static bool projection_supported(yyjson_val *v, unsigned depth) {
    if (depth > 128 || yyjson_is_raw(v)) return false;
    yyjson_val *key, *child;
    size_t i, n;
    if (yyjson_is_arr(v)) {
        yyjson_arr_foreach(v, i, n, child)
            if (!projection_supported(child, depth + 1)) return false;
    } else if (yyjson_is_obj(v)) {
        yyjson_obj_foreach(v, i, n, key, child)
            if (!projection_supported(child, depth + 1)) return false;
    }
    return true;
}

#include "array_reader.inc"

static yyjson_val *projection_open(struct document_input input, struct projection *p) {
    size_t len = input.size;
    if (len < 16384 || !projection_load()) return NULL;
    p->bytes = malloc(len + YYJSON_PADDING_SIZE);
    if (p->bytes && pread(input.fd, p->bytes, len + 1, 0) == (ssize_t)len) {
        memset(p->bytes + len, 0, YYJSON_PADDING_SIZE);
        p->doc = projection_read(p->bytes, len, YYJSON_READ_INSITU | YYJSON_READ_BIGNUM_AS_RAW, NULL, NULL);
    }
    if (!p->doc || !projection_supported(yyjson_doc_get_root(p->doc), 0)) {
        projection_close(p);
        return NULL;
    }
    return yyjson_doc_get_root(p->doc);
}

static yyjson_val *projected_path(yyjson_val *v, const char *path) {
    if (!path) return v;
    while (v) {
        const char *dot = strchr(path, '.');
        size_t length = dot ? (size_t)(dot - path) : strlen(path);
        if (yyjson_is_obj(v)) {
            /* Duplicate keys have last-value semantics in the Python reader. */
            yyjson_val *key, *item, *found = NULL;
            size_t i, n;
            yyjson_obj_foreach(v, i, n, key, item)
                if (yyjson_equals_strn(key, path, length)) found = item;
            v = found;
        } else if (yyjson_is_arr(v)) {
            if (!length || strspn(path, "0123456789") != length) return NULL;
            errno = 0;
            unsigned long idx = strtoul(path, NULL, 10);
            if (errno) return NULL;
            v = yyjson_arr_get(v, idx);
        } else return NULL;
        if (!dot) break;
        path = dot + 1;
    }
    return v;
}

static json_t *projected_value(yyjson_val *v) {
    if (yyjson_is_str(v)) return json_stringn_nocheck(yyjson_get_str(v), yyjson_get_len(v));
    if (yyjson_is_sint(v)) return json_integer(yyjson_get_sint(v));
    if (yyjson_is_uint(v) && yyjson_get_uint(v) <= INT64_MAX) return json_integer((json_int_t)yyjson_get_uint(v));
    if (yyjson_is_bool(v)) return json_boolean(yyjson_get_bool(v));
    if (yyjson_is_null(v)) return json_null();
    if (yyjson_is_real(v)) return json_real(yyjson_get_real(v));
    char buffer[32768];
    size_t n = projection_write(buffer, sizeof(buffer), v, 0, NULL);
    return n ? json_loadb(buffer, n, JSON_DECODE_ANY | JSON_ALLOW_NUL, NULL) : NULL;
}

/* Count the full serialized value but retain only the requested prefix.
 * yyjson has already validated the input and the nesting depth. */
struct json_prefix {
    char *text;
    size_t limit, bytes, chars;
};

static void prefix_ascii(struct json_prefix *p, const char *s, size_t size) {
    if (p->chars < p->limit) {
        size_t n = p->limit - p->chars;
        if (n > size) n = size;
        memcpy(p->text + p->bytes, s, n);
        p->bytes += n;
    }
    p->chars += size;
}

static void prefix_string(struct json_prefix *p, yyjson_val *v) {
    const char *s = yyjson_get_str(v);
    size_t length = yyjson_get_len(v);
    if (p->chars >= p->limit && yyjson_get_subtype(v) == YYJSON_SUBTYPE_NOESC) {
        p->chars += 2 + (ascii_bytes(s, length) ? length : render_chars(s));
        return;
    }
    if (length >= 32768 && yyjson_get_subtype(v) == YYJSON_SUBTYPE_NOESC && ascii_bytes(s, length)) {
        prefix_ascii(p, "\"", 1);
        prefix_ascii(p, s, length);
        prefix_ascii(p, "\"", 1);
        return;
    }
    prefix_ascii(p, "\"", 1);
    for (size_t i = 0; i < length;) {
        unsigned char c = (unsigned char)s[i];
        if (c < 32 || c == '"' || c == '\\') {
            char escaped[6];
            size_t n = json_escape(escaped, c);
            prefix_ascii(p, escaped, n);
            ++i;
        } else {
            size_t n = c < 128 ? 1 : c < 224 ? 2 : c < 240 ? 3 : 4;
            if (p->chars++ < p->limit) {
                memcpy(p->text + p->bytes, s + i, n);
                p->bytes += n;
            }
            i += n;
        }
    }
    prefix_ascii(p, "\"", 1);
}

/* Save the last key node (which points to its value) at the position
 * where the decoded key first appeared. Use a temporary index for wide
 * objects only, bounded by the 32 MiB document limit. */
static size_t prefix_wide_keys(yyjson_val *v, yyjson_val **keys) {
    size_t size = yyjson_obj_size(v), capacity = 64, used = 0, probes = 0;
    while (capacity < 2 * size) capacity *= 2;
    uint32_t *slots = calloc(capacity, sizeof(*slots));
    if (!slots) return 0;
    yyjson_obj_iter it = yyjson_obj_iter_with(v);
    yyjson_val *key;
    while ((key = yyjson_obj_iter_next(&it))) {
        const char *s = yyjson_get_str(key);
        size_t n = yyjson_get_len(key);
        uint32_t hash = UINT32_C(2166136261);
        for (size_t k = 0; k < n; ++k) hash = (hash ^ (unsigned char)s[k]) * UINT32_C(16777619);
        size_t pos = hash & (capacity - 1);
        while (slots[pos] && !yyjson_equals_strn(keys[slots[pos] - 1], s, n)) {
            if (++probes > 16 * size) {
                free(slots);
                return 0;
            }
            pos = (pos + 1) & (capacity - 1);
        }
        if (!slots[pos]) slots[pos] = (uint32_t)++used;
        keys[slots[pos] - 1] = key;
    }
    free(slots);
    return used;
}

enum { SMALL_KEYS = 16, ROW_KEYS = 96 };
struct prefix_layout {
    /* Cumulative rendered key lengths exclude punctuation and values. */
    yyjson_val *keys[ROW_KEYS];
    size_t size, chars[ROW_KEYS];
};

static inline size_t projection_keys(yyjson_val *v, yyjson_val **keys, size_t previous, size_t *shared) {
    yyjson_val *key, *child;
    size_t i, count, used = 0;
    /* Reuse the layout on uniform wide rows. A longer row already
     * needs a fresh index, including rows with repeated fields. */
    if (yyjson_obj_size(v) > SMALL_KEYS && yyjson_obj_size(v) > previous)
        return prefix_wide_keys(v, keys);
    /* Matching an already unique prefix also rules out duplicates
     * in it. Continue checking normally after the first different key. */
    yyjson_obj_foreach(v, i, count, key, child) {
        const char *s = yyjson_get_str(key);
        size_t n = yyjson_get_len(key);
        if (i < previous) {
            if (yyjson_equals_strn(keys[i], s, n)) {
                keys[used++] = key;
                continue;
            }
            previous = i;
        }
        if (count > SMALL_KEYS) return prefix_wide_keys(v, keys);
        size_t j = 0;
        while (j < used && !yyjson_equals_strn(keys[j], s, n)) ++j;
        if (j == used) ++used;
        keys[j] = key;
    }
    *shared = previous < used ? previous : used;
    return used;
}

static bool prefix_value(struct json_prefix *p, yyjson_val *v, struct prefix_layout *layout) {
    size_t i, count;
    yyjson_val *child;
    if (yyjson_is_obj(v)) {
        yyjson_val *local[SMALL_KEYS], **keys = layout ? layout->keys : local;
        size_t size = yyjson_obj_size(v), used = 0, shared = 0;
        bool count_only = p->chars >= p->limit;
        if (size > (layout ? COUNT(layout->keys) : COUNT(local))) {
            layout = NULL;
            keys = malloc(size * sizeof(*keys));
            if (!keys) return false;
        }
        used = projection_keys(v, keys, layout ? layout->size : 0, &shared);
        if (layout) layout->size = count_only ? used : 0;
        if (count_only) {
            p->chars += used ? 2 * used + 1 : 2;  /* braces, commas and colons */
            size_t start = p->chars;
            if (shared) p->chars += layout->chars[shared - 1];
            for (i = shared; i < used; ++i) {
                prefix_string(p, keys[i]);
                if (layout) layout->chars[i] = p->chars - start;
            }
        } else prefix_ascii(p, "{", 1);
        for (i = 0; i < used; ++i) {
            if (!count_only) {
                if (i) prefix_ascii(p, ",", 1);
                prefix_string(p, keys[i]);
                prefix_ascii(p, ":", 1);
            }
            if (!prefix_value(p, yyjson_obj_iter_get_val(keys[i]), NULL)) break;
        }
        if (!layout && keys != local) free(keys);
        if (i < used || (size && !used)) return false;
        if (!count_only) prefix_ascii(p, "}", 1);
    } else if (yyjson_is_arr(v)) {
        prefix_ascii(p, "[", 1);
        yyjson_arr_foreach(v, i, count, child) {
            if (i) prefix_ascii(p, ",", 1);
            if (!prefix_value(p, child, NULL)) return false;
        }
        prefix_ascii(p, "]", 1);
    } else if (yyjson_is_str(v)) {
        prefix_string(p, v);
    } else if (yyjson_is_null(v)) {
        prefix_ascii(p, "null", 4);
    } else if (yyjson_is_bool(v)) {
        if (yyjson_get_bool(v)) prefix_ascii(p, "true", 4);
        else prefix_ascii(p, "false", 5);
    } else if (p->chars >= p->limit && yyjson_is_int(v)) {
        uint64_t number = yyjson_get_uint(v);
        if (yyjson_is_sint(v) && yyjson_get_sint(v) < 0) {
            number = 0 - number;
            ++p->chars;
        }
        while (number >= 100) {
            p->chars += 2;
            number /= 100;
        }
        p->chars += 1 + (number >= 10);
    } else {
        char text[48];
        if (!projection_scalar(text, v)) return false;
        prefix_ascii(p, text, strlen(text));
    }
    return true;
}

static json_t *prefix_result(const struct json_prefix *p) {
    if (p->chars > p->limit) return json_preview(p->text, p->bytes, p->chars);
    return json_loadb(p->text, p->bytes, JSON_DECODE_ANY | JSON_ALLOW_NUL, NULL);
}

static json_t *projected_field(yyjson_val *v, size_t limit) {
    if (!limit) return projected_value(v);
    if (!yyjson_is_str(v) || yyjson_get_len(v) < 32768) {
        json_auto_t *value = projected_value(v);
        if (value) return bounded_value(value, limit);
    }
    if (limit > 1024 * 1024) return NULL;
    struct json_prefix p = {.text = malloc(4 * limit), .limit = limit};
    json_t *result = NULL;
    if (p.text && prefix_value(&p, v, NULL)) result = prefix_result(&p);
    free(p.text);
    return result;
}

struct field_query {
    const char **fields;
    size_t count;
    json_t *values;
    struct json_prefix preview;
    struct local_save *save;
    const char *path;
    size_t limit;
    bool streaming;
};

static void pretty_line(struct output *out, unsigned depth) {
    char *data = output_space(out, 1 + 2 * depth);
    if (!data) return;
    data[out->size++] = '\n';
    memset(data + out->size, ' ', 2 * depth);
    out->size += 2 * depth;
    data[out->size] = 0;
}

static void pretty_string(struct output *out, yyjson_val *v) {
    const char *s = yyjson_get_str(v), *end = s + yyjson_get_len(v);
    append_bytes(out, "\"", 1);
    if (yyjson_get_subtype(v) == YYJSON_SUBTYPE_NOESC) append_bytes(out, s, (size_t)(end - s));
    else {
        while (s < end) {
            write_json_body(out, s);
            s += strlen(s);
            if (s == end) break;
            append_bytes(out, "\\u0000", 6);
            ++s;
        }
    }
    append_bytes(out, "\"", 1);
}

/* Write one validated value with Python's indentation. No temporary tree
 * or full serialized copy is needed, even for the largest selected array. */
static bool pretty_value(struct output *out, yyjson_val *v, unsigned depth) {
    if (yyjson_is_str(v)) {
        pretty_string(out, v);
    } else if (yyjson_is_obj(v)) {
        yyjson_val *local[SMALL_KEYS], **keys = local;
        size_t size = yyjson_obj_size(v), used, shared = 0;
        if (size > COUNT(local)) keys = malloc(size * sizeof(*keys));
        if (!keys) return false;
        used = projection_keys(v, keys, 0, &shared);
        append_bytes(out, "{", 1);
        size_t i;
        for (i = 0; i < used; ++i) {
            if (i) append_bytes(out, ",", 1);
            pretty_line(out, depth + 1);
            pretty_string(out, keys[i]);
            append_bytes(out, ": ", 2);
            if (!pretty_value(out, yyjson_obj_iter_get_val(keys[i]), depth + 1)) break;
        }
        if (keys != local) free(keys);
        if (i != used || (size && !used)) return false;
        if (used) pretty_line(out, depth);
        append_bytes(out, "}", 1);
    } else if (yyjson_is_arr(v)) {
        append_bytes(out, "[", 1);
        size_t i, n;
        yyjson_val *item;
        yyjson_arr_foreach(v, i, n, item) {
            if (i) append_bytes(out, ",", 1);
            pretty_line(out, depth + 1);
            if (!pretty_value(out, item, depth + 1)) return false;
        }
        if (n) pretty_line(out, depth);
        append_bytes(out, "]", 1);
    } else {
        char text[48];
        if (!projection_scalar(text, v)) return false;
        append_bytes(out, text, strlen(text));
    }
    return !out->overflow;
}

/* One requested array can be written in source order. Keep the anonymous
 * destination private until the entire input (including later fields) passes. */
static bool save_array_part(struct field_query *q, const char *field, struct array_part *part) {
    struct output *out = &q->save->buffer;
    if (!part->offset) {
        q->streaming = true;
        q->preview.limit = q->limit;
        append(out, "{\n  \"file\": ");
        json_path(out, q->path);
        append(out, ",\n  \"values\": {\n    ");
        write_json_string(out, field);
        append(out, ": [");
    }
    size_t i, n;
    yyjson_val *item;
    yyjson_arr_foreach(yyjson_doc_get_root(part->doc), i, n, item) {
        if (part->offset || i) append_bytes(out, ",", 1);
        pretty_line(out, 3);
        if (!pretty_value(out, item, 3)) return false;
        if (out->size >= 65536 && !save_flush(q->save)) return false;
    }
    if (part->last) append(out, "%s]\n  },\n  \"missing\": []\n}\n", part->offset || n ? "\n    " : "");
    return !out->overflow;
}

static bool array_fields(void *context, struct array_part *part) {
    struct field_query *q = context;
    yyjson_val *root = yyjson_doc_get_root(part->doc);
    bool whole = false;
    for (size_t i = 0; i < q->count; ++i) {
        const char *field = q->fields[i], *suffix = field;
        if (part->key) {
            const char *dot = strchr(field, '.');
            size_t n = dot ? (size_t)(dot - field) : strlen(field);
            if (!yyjson_equals_strn(part->key, field, n)) continue;
            if (!dot && whole) continue;
            /* A later occurrence of the same property supersedes even
             * subfields which were present only in the earlier value. */
            if (!part->offset) {
                if (q->streaming) return false;  /* restart on a replacement field */
                json_object_del(q->values, field);
            }
            suffix = dot ? dot + 1 : NULL;
        }
        yyjson_val *v = root;
        if (yyjson_is_arr(root)) {
            if (!suffix) {
                whole = true;
                struct json_prefix *p = &q->preview;
                if (q->save && !save_array_part(q, field, part)) return false;
                if (!p->limit) return false;
                if (!part->offset) {
                    p->bytes = p->chars = 0;
                    if (!p->text) p->text = malloc(4 * p->limit);
                    if (!p->text) return false;
                    prefix_ascii(p, "[", 1);
                }
                size_t j, n;
                yyjson_val *item;
                struct prefix_layout layout = {0};  /* borrowed keys live for this batch */
                yyjson_arr_foreach(root, j, n, item) {
                    if (part->offset || j) prefix_ascii(p, ",", 1);
                    if (!prefix_value(p, item, &layout)) return false;
                }
                if (part->last) {
                    prefix_ascii(p, "]", 1);
                    if (json_object_set_new(q->values, field, prefix_result(p))) return false;
                }
                continue;
            }
            size_t digits = strspn(suffix, "0123456789");
            if (!digits || (suffix[digits] && suffix[digits] != '.')) continue;
            errno = 0;
            unsigned long index = strtoul(suffix, NULL, 10);
            if (errno || index < part->offset || index - part->offset >= yyjson_arr_size(root)) continue;
            v = yyjson_arr_get(root, index - part->offset);
            suffix = suffix[digits] ? suffix + digits + 1 : NULL;
        }
        v = projected_path(v, suffix);
        if (v && json_object_set_new(q->values, field, projected_field(v, q->preview.limit))) return false;
    }
    return true;
}

static json_t *projected_fields(struct document_input input, struct field_query *query) {
    size_t limit = query->preview.limit;
    if (input.size >= ARRAY_MIN_BYTES && limit <= 1024 * 1024) {
        query->values = json_object();
        bool ok = query->values && array_scan(input, array_fields, query);
        free(query->preview.text);
        if (ok) return query->values;
        json_decref(query->values);
        if (query->streaming) return NULL;
    }
    struct projection p = {0};
    yyjson_val *root = projection_open(input, &p);
    if (!root) return NULL;
    json_t *values = json_object();
    for (size_t i = 0; values && i < query->count; ++i) {
        const char *field = query->fields[i];
        yyjson_val *v = projected_path(root, field);
        if (v && json_object_set_new(values, field, projected_field(v, limit))) {
            json_decref(values);
            values = NULL;
        }
    }
    projection_close(&p);
    return values;
}
#endif
