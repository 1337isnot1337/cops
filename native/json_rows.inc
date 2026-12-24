#ifdef COPS_JANSSON
/* Common local JSON projections. Unusual options and encodings go to
 * the Python implementation. */
struct table_options {
    const char *path, *field, *columns[64];
    struct { char key[256]; const char *value; } where[16];
    size_t count, filters;
    long limit, chars;
    bool shape, tail, log, json, count_all, bare, preview_rows;
    uint64_t total;
    struct tally *tally;
    struct local_save *save;
};

static bool table_options(int argc, char **argv, struct table_options *o) {
    bool columns_done = false;
    for (int i = 0; i < argc; ++i) {
        const char *s = argv[i];
        if (*s != '-') {
            if (!o->path) o->path = s;
            else if (o->shape && !o->field) o->field = s;
            else {
                if (o->shape || columns_done || o->count == COUNT(o->columns) || !ascii(s)) return false;
                for (size_t j = 0; j < o->count; ++j)
                    if (!strcmp(s, o->columns[j])) return false;
                o->columns[o->count++] = s;
            }
            continue;
        }
        if (o->count) columns_done = true;
        const char *value = NULL;
        char flag;
        if (s[1] != '-') {
            ++s;
            if (!*s) return false;
            /* argparse accepts -ctn5, -pitems, -twk=v and -n=3. */
            while (*s == 't' || *s == 'c' || *s == 'b') {
                if (o->tally || (*s != 't' && o->shape)) return false;
                if (*s == 't') o->tail = true;
                else if (*s == 'b') o->bare = true;
                else o->count_all = true;
                ++s;
            }
            if (!*s) continue;
            flag = *s++;
            if (flag != 'n' && flag != 'w' && flag != 'p') return false;
            if (*s) value = s + (*s == '=');
            else if (++i < argc) value = argv[i];
        } else if (!strcmp(s, "--json")) { o->json = true; continue; }
        else if (!strcmp(s, "--jsonl")) { o->log = true; continue; }
        else if (!o->tally && !strcmp(s, "--tail")) { o->tail = true; continue; }
        else if (!o->shape && !o->tally && !strcmp(s, "--bare")) { o->bare = true; continue; }
        else if (!o->shape && !o->tally && !strcmp(s, "--count")) { o->count_all = true; continue; }
        else if ((value = numeric_option(argc, argv, &i, 0, "--limit"))) flag = 'n';
        else if ((value = numeric_option(argc, argv, &i, 0, "--chars"))) flag = 'C';
        else if ((value = numeric_option(argc, argv, &i, 0, "--path"))) flag = 'p';
        else if ((value = numeric_option(argc, argv, &i, 0, "--where"))) flag = 'w';
        else return false;
        if (!value || !*value || *value == '-' || (o->shape && flag != 'n')) return false;
        if (flag == 'n' || flag == 'C') {
            if (!positive(value, flag == 'n' ? &o->limit : &o->chars)) return false;
        } else if (flag == 'p') o->field = value;
        else {
            if (!valid_utf8(value) || o->filters == COUNT(o->where)) return false;
            size_t n = strcspn(value, "=");
            if (!n || n >= sizeof(o->where[0].key) || !value[n]) return false;
            memcpy(o->where[o->filters].key, value, n);
            if (!ascii(o->where[o->filters].key)) return false;
            o->where[o->filters++].value = value + n + 1;
        }
    }
    if (!o->path || !simple_path(o->path) || (o->tally ? o->count > 1 : !o->shape && !o->count) ||
        (o->field && !ascii(o->field)))
        return false;
    size_t n = strlen(o->path);
    if (gzip_path(o->path)) n -= 3;
    if ((n >= 6 && !strncasecmp(o->path + n - 6, ".jsonl", 6)) ||
        (n >= 7 && !strncasecmp(o->path + n - 7, ".ndjson", 7))) o->log = true;
    return !o->log || o->shape || !o->field;
}

static bool table_string(const char *s) {
    return *s && *s != ' ' && s[strlen(s) - 1] != ' ' && strcmp(s, "?") && strcmp(s, "null") && py_printable(s);
}

/* Retain descriptions for the visible page, or every field for --save.
 * A negative length denotes an unsized scalar. */
struct description {
    const char *type;
    long length;
};

struct shape_field {
    const char *key;
    struct description value;
};

struct shape_page {
    struct description value, sample;
    size_t count, skip, take;
    struct shape_field *fields;
};

static bool shape_page_init(struct shape_page *page, const struct table_options *o, size_t count) {
    page->count = count;
    if (o->save && count > 65536) return false;
    page->take = o->save || count < (size_t)o->limit ? count : (size_t)o->limit;
    page->skip = o->tail ? count - page->take : 0;
    if (page->take) page->fields = calloc(page->take, sizeof(*page->fields));
    return !page->take || page->fields;
}

static void table_kind(struct output *out, struct description d) {
    if (out->json) {
        append(out, "\"type\":\"%s\"", d.type);
        if (d.length >= 0) append(out, ",\"length\":%ld", d.length);
    } else {
        append(out, "%s", d.type);
        if (d.length >= 0) append(out, "[%ld]", d.length);
    }
}

static void shape_result(const struct table_options *o, const struct shape_page *p, struct output *out) {
    const char *sample = o->tail ? "last" : "first";
    if (out->json) {
        append(out, ",\"field\":");
        if (o->field) write_json_string(out, o->field);
        else append(out, "null");
        if (o->log) append(out, ",\"record\":\"%s\"", sample);
        append(out, ",");
    } else if (o->log) append(out, "%s ", sample);
    table_kind(out, p->value);
    if (p->sample.type) {
        if (out->json) append(out, ",\"sample\":{");
        else append(out, " %s ", sample);
        table_kind(out, p->sample);
        if (out->json) append(out, "}");
    }
    if (!strcmp(p->sample.type ? p->sample.type : p->value.type, "object")) {
        if (out->json) append(out, ",\"fields\":{");
        for (size_t i = 0; i < p->take; ++i) {
            const char *key = p->fields[i].key;
            if (out->json) {
                if (i) append(out, ",");
                write_json_string(out, key);
                append(out, ":{");
            } else {
                append(out, "\n");
                if (*key && !strchr(key, ' ') && py_printable(key)) append(out, "%s", key);
                else write_json_string(out, key);
                append(out, " ");
            }
            table_kind(out, p->fields[i].value);
            if (out->json) append(out, "}");
        }
        if (out->json) append(out, "},\"more\":%zu", p->count - p->take);
        else if (p->count > p->take) append(out, "\n+%zu", p->count - p->take);
    }
    append(out, out->json ? "}\n" : "\n");
}

static int render_shape(const struct table_options *o, const struct shape_page *p, struct output *out) {
    struct shape_page visible = *p;
    if (o->save) {
        shape_result(o, p, &o->save->buffer);
        if (visible.take > (size_t)o->limit) {
            visible.take = (size_t)o->limit;
            if (o->tail) visible.fields += p->count - visible.take;
        }
    }
    shape_result(o, &visible, out);
    return 0;
}

static long string_length(const char *s, size_t bytes) {
    long chars = 0;
    for (size_t i = 0; i < bytes; ++i) chars += (s[i] & 0xc0) != 0x80;
    return chars;
}

static struct description describe_value(json_t *v) {
    if (json_is_object(v)) return (struct description){"object", json_object_size(v)};
    if (json_is_array(v)) return (struct description){"array", json_array_size(v)};
    if (json_is_string(v))
        return (struct description){"string", string_length(json_string_value(v), json_string_length(v))};
    return (struct description){json_is_number(v) ? "number" : json_is_boolean(v) ? "boolean" : "null", -1};
}

static int table_shape(const struct table_options *o, json_t *value, struct output *out) {
    if (!value) return DEFER;
    struct shape_page p = {.value = describe_value(value)};
    if (json_array_size(value)) {
        value = json_array_get(value, o->tail ? json_array_size(value) - 1 : 0);
        p.sample = describe_value(value);
    }
    if (json_is_object(value)) {
        if (!shape_page_init(&p, o, json_object_size(value))) return DEFER;
        const char *key;
        json_t *v;
        size_t i = 0;
        json_object_foreach(value, key, v) {
            if (i >= p.skip + p.take) break;
            if (i >= p.skip) p.fields[i - p.skip] = (struct shape_field){key, describe_value(v)};
            ++i;
        }
    }
    int rc = render_shape(o, &p, out);
    free(p.fields);
    return rc;
}

#include "tally.inc"

/* A counted read keeps the same visible page and lookahead as a preview.
 * Later matches contribute only to the total. */
static bool keep_match(struct table_options *o) {
    return !o->count_all || ++o->total <= (uint64_t)o->limit + 1;
}

static bool store_table_row(const struct table_options *o, json_t *rows, json_t *row, bool projected);

static bool table_collect(struct table_options *o, json_t *rows, json_t *row) {
    for (size_t i = 0; i < o->filters; ++i) {
        json_t *v = select_value(row, o->where[i].key);
        if (!v || json_is_object(v) || json_is_array(v)) return true;
        const char *s = json_string_value(v);
        if (s) {
            if (strlen(s) != json_string_length(v)) return false;
            if (strcmp(s, o->where[i].value)) return true;
        } else {
            struct output text = {0};
            if (!render_value(&text, v, true, 0)) return false;
            if (strcmp(text.bytes, o->where[i].value)) return true;
        }
    }
    if (!keep_match(o)) return true;
    return o->tally ? tally_item(o, row) : store_table_row(o, rows, row, false);
}

#ifdef COPS_YYJSON
/* A JSON object with repeated keys has fewer fields after decoding. Defer
 * descriptions of such objects to Jansson to preserve its order and lengths. */
static struct description describe_projected(yyjson_val *v) {
    if (yyjson_is_obj(v)) {
        json_auto_t *seen = json_object();
        size_t i, count;
        yyjson_val *k, *item;
        yyjson_obj_foreach(v, i, count, k, item) {
            const char *key = yyjson_get_str(k);
            if (strlen(key) != yyjson_get_len(k) || json_object_get(seen, key) ||
                json_object_set(seen, key, json_null())) return (struct description){0};
        }
        return (struct description){"object", yyjson_obj_size(v)};
    }
    if (yyjson_is_arr(v)) return (struct description){"array", yyjson_arr_size(v)};
    if (yyjson_is_str(v)) return (struct description){"string", string_length(yyjson_get_str(v), yyjson_get_len(v))};
    return (struct description){yyjson_is_bool(v) ? "boolean" : yyjson_is_null(v) ? "null" : "number", -1};
}

static int projected_shape(const struct table_options *o, yyjson_val *value, long array_size, struct output *out) {
    if (array_size < 0 && yyjson_is_arr(value)) {
        array_size = (long)yyjson_arr_size(value);
        value = o->tail ? yyjson_arr_get_last(value) : yyjson_arr_get_first(value);
    }
    struct shape_page p = {0};
    if (array_size >= 0) p.value = (struct description){"array", array_size};
    if (array_size != 0) {
        if (!value) return DEFER;
        struct description d = describe_projected(value);
        if (!d.type) return DEFER;
        if (array_size > 0) p.sample = d;
        else p.value = d;
    }
    if (yyjson_is_obj(value)) {
        if (!shape_page_init(&p, o, yyjson_obj_size(value))) return DEFER;
        yyjson_val *k, *item;
        size_t i, count;
        yyjson_obj_foreach(value, i, count, k, item) {
            if (i >= p.skip + p.take) break;
            if (i < p.skip) continue;
            struct description d = describe_projected(item);
            if (!d.type) {
                free(p.fields);
                return DEFER;
            }
            p.fields[i - p.skip] = (struct shape_field){yyjson_get_str(k), d};
        }
    }
    int rc = render_shape(o, &p, out);
    free(p.fields);
    return rc;
}

/* Return -1 when a scalar needs the reference handler. */
static int projected_match(const struct table_options *o, yyjson_val *item) {
    for (size_t k = 0; k < o->filters; ++k) {
        yyjson_val *v = projected_path(item, o->where[k].key);
        if (!v || yyjson_is_ctn(v)) return 0;
        if (yyjson_is_str(v)) {
            if (!yyjson_equals_str(v, o->where[k].value)) return 0;
        } else {
            char text[48];
            if (!projection_scalar(text, v)) return -1;
            if (strcmp(text, o->where[k].value)) return 0;
        }
    }
    return 1;
}

static bool projected_row(const struct table_options *o, yyjson_val *item, json_t *rows) {
    if (o->tally) return tally_projected(o, item);
    json_auto_t *row = json_object();
    size_t preview = o->preview_rows && o->json ? (size_t)o->chars : 0;
    for (size_t i = 0; i < o->count; ++i) {
        yyjson_val *v = projected_path(item, o->columns[i]);
        if (v && json_object_set_new(row, o->columns[i], projected_field(v, preview))) return false;
    }
    return store_table_row(o, rows, row, true);
}

static bool projected_rows(struct table_options *o, yyjson_val *array, json_t *rows) {
    if (!yyjson_is_arr(array)) return false;
    if (o->tally) {
        size_t i, count;
        yyjson_val *item;
        yyjson_arr_foreach(array, i, count, item) {
            int match = projected_match(o, item);
            if (match < 0 || (match && !tally_projected(o, item))) return false;
        }
        return true;
    }
    size_t cap = yyjson_arr_size(array);
    if (!cap) return true;
    if (cap > (size_t)o->limit + 1) cap = (size_t)o->limit + 1;
    yyjson_val **page = calloc(cap, sizeof(*page));
    if (!page) return false;
    bool ok = true;
    size_t i, count, hits = 0;
    yyjson_val *item;
    /* yyjson's compound arrays are sequential. Keep only the last page for
     * tail queries instead of seeking backwards through the array per row. */
    yyjson_arr_foreach(array, i, count, item) {
        int match = projected_match(o, item);
        if (match < 0) {
            ok = false;
            break;
        }
        if (!match) continue;
        if (hits < cap || o->tail) page[hits % cap] = item;
        ++hits;
        if (!o->tail && hits == cap && !o->count_all) break;
    }
    o->total = hits;
    for (i = 0; ok && i < hits && i < cap; ++i)
        ok = projected_row(o, page[o->tail ? (hits - i - 1) % cap : i], rows);
    free(page);
    return ok;
}

struct array_page {
    yyjson_val *items[129];
    yyjson_doc *docs[129];
    struct table_options *options;
    size_t capacity, hits, bytes, keys;
    struct shape_field fields[128];
    size_t names;
    bool found;
};

static bool array_collect(void *context, struct array_part *part) {
    struct array_page *page = context;
    struct table_options *o = page->options;
    yyjson_val *array = yyjson_doc_get_root(part->doc), *item;
    if (part->key && o->shape && !o->field) {
        if (!part->last) return true;
        const char *key = yyjson_get_str(part->key);
        size_t length = yyjson_get_len(part->key);
        if (page->keys == COUNT(page->fields) || length != strlen(key) || (page->names += length) > 65536)
            return false;
        for (size_t i = 0; i < page->keys; ++i)
            if (!strcmp(page->fields[i].key, key)) return false;
        struct description d = describe_projected(array);
        if (!d.type) return false;
        if (yyjson_is_arr(array)) d.length += (long)part->offset;
        char *name = strdup(key);
        if (!name) return false;
        page->fields[page->keys++] = (struct shape_field){name, d};
        return true;
    }
    if (part->key && o->field && !yyjson_equals_str(part->key, o->field)) return true;
    if (!!part->key != !!o->field || !yyjson_is_arr(array)) return false;
    if (!part->offset && page->found) return false;  /* duplicate key */
    page->found = true;
    size_t i, n, last = SIZE_MAX;
    bool ok = true;
    yyjson_arr_foreach(array, i, n, item) {
        if (!o->tail && !o->count_all && !o->tally && page->hits >= page->capacity) {
            page->hits += n - i;
            break;
        }
        int hit = projected_match(o, item);
        if (hit < 0 || (hit && o->tally && !tally_projected(o, item))) {
            ok = false;
            break;
        }
        if (!hit || o->tally) continue;
        if (o->tail || page->hits < page->capacity) {
            last = page->hits % page->capacity;
            if (page->docs[last]) {
                page->bytes -= yyjson_doc_get_read_size(page->docs[last]);
                yyjson_doc_free(page->docs[last]);
                page->docs[last] = NULL;
            }
            page->items[last] = item;
        }
        ++page->hits;
    }
    /* Slots expire in arrival order. Only the last retained row of a
     * batch owns the document shared by all its preceding rows. */
    if (last != SIZE_MAX) {
        page->docs[last] = part->doc;
        page->bytes += yyjson_doc_get_read_size(part->doc);
        part->doc = NULL;
    }
    return ok && page->bytes <= 1024 * 1024;
}

static bool array_projection(struct document_input input, struct table_options *o, json_t *rows, struct output *out) {
    struct array_page page = {.options = o, .capacity = o->shape || o->tally ? 1 : (size_t)o->limit + 1};
    if (page.capacity > COUNT(page.docs) || (o->field && strchr(o->field, '.'))) return false;
    bool ok = array_scan(input, array_collect, &page);
    if (ok && !page.found && o->shape && !o->field) {
        size_t take = o->save || page.keys < (size_t)o->limit ? page.keys : (size_t)o->limit;
        size_t skip = o->tail ? page.keys - take : 0;
        struct shape_page p = {.value = {"object", (long)page.keys}, .count = page.keys,
                               .take = take, .fields = page.fields + skip};
        ok = render_shape(o, &p, out) == 0;
    } else if (!page.found) ok = false;
    else if (ok && o->shape) {
        yyjson_val *sample = page.hits ? page.items[0] : NULL;
        ok = projected_shape(o, sample, (long)page.hits, out) == 0;
    } else if (ok && !o->tally) {
        for (size_t i = 0; ok && i < page.hits && i < page.capacity; ++i) {
            size_t slot = o->tail ? (page.hits - 1 - i) % page.capacity : i;
            ok = projected_row(o, page.items[slot], rows);
        }
        if (ok) o->total = page.hits;
    }
    for (size_t i = 0; i < page.capacity; ++i) yyjson_doc_free(page.docs[i]);
    for (size_t i = 0; i < page.keys; ++i) free((char *)page.fields[i].key);
    if (!ok) {
        json_array_clear(rows);
        if (o->tally) {
            if (o->tally->counts) json_object_clear(o->tally->counts);
            *o->tally = (struct tally){.counts = o->tally->counts};
        }
    }
    return ok;
}
#endif

static bool table_record(struct table_options *o, json_t *rows, char *data, size_t len,
                         bool projected, bool selective) {
#ifdef COPS_YYJSON
    /* A short preview usually needs no extra library. On long pages and
     * oversized records materialize only requested columns. A rendered row
     * can use either parser. */
    if (projected || selective || (o->preview_rows && !o->count_all && len >= 16384 && projection_load())) {
        yyjson_doc *doc = projection_read(data, len, YYJSON_READ_BIGNUM_AS_RAW, NULL, NULL);
        if (doc) {
            yyjson_val *item = yyjson_doc_get_root(doc);
            int match = projection_supported(item, 0) ? projected_match(o, item) : -1;
            bool ok = match == 0 || (match == 1 && (!keep_match(o) || projected_row(o, item, rows)));
            yyjson_doc_free(doc);
            if (ok) return true;
        }
        if (projected) return false;
    }
#else
    (void)projected;
    (void)selective;
#endif
    json_auto_t *row = json_loadb(data, len, JSON_DECODE_ANY | JSON_ALLOW_NUL, NULL);
    return row && table_collect(o, rows, row);
}

/* A cut line is read again in the next window, so neither direction
 * needs to assemble or parse partial JSON. */
static bool table_log(struct table_options *o, json_t *rows, bool *projected, const char *dest) {
    FILE *f = open_log_input(o->path);
    if (!f) return false;
    struct stat st;
    if (fstat(fileno(f), &st) || st.st_size < 0 || (dest && !save_begin(o->save, dest, fileno(f)))) {
        fclose(f);
        return false;
    }
    const size_t max_line = 32 * 1024 * 1024;
    size_t need = o->count_all ? SIZE_MAX : o->shape ? 1 : (size_t)o->limit + 1;
    size_t capacity = 65536;
    off_t remaining = st.st_size;
#ifdef COPS_YYJSON
    *projected = (o->filters || o->tally || o->count_all) && remaining >= (off_t)capacity && projection_load();
#endif
    char *data = malloc(capacity);
    bool ok = data != NULL, selective = false;
    while (ok && remaining && json_array_size(rows) < need) {
#ifdef COPS_YYJSON
        /* The page needs more than one window, so the library pays for itself. */
        selective = o->preview_rows && !o->count_all && remaining < st.st_size && projection_load();
#endif
        bool cut = remaining > (off_t)capacity;
        size_t size = cut ? capacity : (size_t)remaining;
        off_t start = o->tail ? remaining - (off_t)size : st.st_size - remaining;
        if (pread(fileno(f), data, size, start) != (ssize_t)size) {
            ok = false;
            break;
        }
        char *begin = data, *end = data + size;
        while (begin < end && json_array_size(rows) < need) {
            char *p = o->tail ? memrchr(begin, '\n', end - begin) : memchr(begin, '\n', end - begin);
            if (cut && !p) break;
            char *first = o->tail && p ? p + 1 : begin;
            char *last = !o->tail && p ? p : end;
            if (o->tail) end = p ? p : begin;
            else begin = p ? p + 1 : end;
            if ((size_t)(last - first) > max_line) {
                ok = false;
                break;
            }
            while (first < last && (*first == ' ' || *first == '\t' || *first == '\r')) ++first;
            if (first != last && !table_record(o, rows, first, last - first, *projected, selective)) {
                ok = false;
                break;
            }
        }
        size_t used = size - (size_t)(end - begin);
        remaining -= (off_t)used;
        if (ok && !used) {
            if (capacity > max_line) {
                ok = false;
                break;
            }
            capacity = capacity < max_line ? capacity * 2 : max_line + 1;
            char *next = realloc(data, capacity);
            if (next) data = next;
            else ok = false;
        }
    }
    free(data);
    fclose(f);
    return ok;
}

static bool render_cell(struct output *out, json_t *value, size_t limit) {
    if (out->json) {
        if (!limit) return render_value(out, value, true, 0);
        json_auto_t *shown = bounded_value(value, limit);
        return shown && render_value(out, shown, true, 0);
    }
    const char *text = json_string_value(value);
    if (text && strlen(text) != json_string_length(value)) return false;
    struct output compact = {.capacity = 8192};
    if (!text || !table_string(text)) {
        if (!render_value(&compact, value, true, 0)) {
            free(compact.large);
            return false;
        }
        text = compact.large ? compact.large : compact.bytes;
    }
    size_t keep = prefix_bytes(text, limit);
    append(out, "%.*s%s", (int)keep, text, text[keep] ? "…" : "");
    free(compact.large);
    return !out->overflow;
}

static bool render_table_row(const struct table_options *o, json_t *row, bool projected, struct output *out) {
    if (o->json) append(out, "{");
    /* projected_field has already bounded JSON previews. */
    size_t limit = projected && o->preview_rows && o->json ? 0 : (size_t)o->chars;
    size_t present = 0;
    for (size_t j = 0; j < o->count; ++j) {
        const char *column = o->columns[j];
        json_t *v = projected ? json_object_get(row, column) : select_value(row, column);
        if (!o->json && j) append(out, "\t");
        if (!v) {
            if (!o->json) append(out, "?");
            continue;
        }
        if (o->json) {
            if (present++) append(out, ",");
            write_json_string(out, column);
            append(out, ":");
        }
        if (!render_cell(out, v, limit)) return false;
    }
    append(out, o->json ? "}" : "\n");
    return !out->overflow;
}

/* JSONL records expire after each parse. Keep only their displayed bytes
 * for previews, and a placeholder for the extra match that sets "more". */
static bool store_table_row(const struct table_options *o, json_t *rows, json_t *row, bool projected) {
    if (!o->preview_rows) return json_array_append(rows, row) == 0;
    if (!row) return false;
    if (json_array_size(rows) == (size_t)o->limit) return json_array_append(rows, json_null()) == 0;
    OUTPUT_BUFFER(line);
    line.json = o->json;
    if (!render_table_row(o, row, projected, &line)) return false;
    return json_array_append_new(rows, json_stringn_nocheck(output_text(&line), line.size)) == 0;
}

static int row_result(const struct table_options *o, json_t *rows, bool projected, struct output *out) {
    if (o->tally) return render_tally(o, out);
    size_t count = json_array_size(rows);
    bool more = count > (size_t)o->limit;
    if (more) --count;
    if (o->count_all && !o->json) append(out, "%" PRIu64 " %s\n", o->total, o->total == 1 ? "row" : "rows");
    if (!count && !o->json) return 1;
    if (o->json || !o->bare) {
        if (o->json) append(out, ",\"columns\":[");
        for (size_t i = 0; i < o->count; ++i) {
            if (i) append(out, o->json ? "," : "\t");
            if (o->json || !table_string(o->columns[i])) write_json_string(out, o->columns[i]);
            else append(out, "%s", o->columns[i]);
        }
        if (o->json) append(out, "],\"rows\":[");
        else append(out, "\n");
    }
    if (!o->json && more && o->tail) append(out, "...\n");
    for (size_t i = 0; i < count && !out->overflow; ++i) {
        json_t *row = json_array_get(rows, o->tail ? count - i - 1 : i);
        if (o->json && i) append(out, ",");
        if (o->preview_rows) append_bytes(out, json_string_value(row), json_string_length(row));
        else if (!render_table_row(o, row, projected, out)) return DEFER;
    }
    if (o->json) {
        append(out, "],\"more\":%s", more ? "true" : "false");
        if (o->count_all) append(out, ",\"total\":%" PRIu64, o->total);
        append(out, "}\n");
    }
    else if (more && !o->tail) append(out, "...\n");
    return count ? 0 : 1;
}

static int table_rows(const struct table_options *o, json_t *rows, bool projected, struct output *out) {
    int status = row_result(o, rows, projected, out);
    if (o->save && status != DEFER) {
        struct table_options raw = *o;
        raw.json = true;
        /* Row selection is part of the query, group limits are only for display. */
        raw.chars = o->tally ? LONG_MAX : 0;
        if (o->tally) raw.limit = LONG_MAX;
        if (row_result(&raw, rows, projected, &o->save->buffer) != status) return DEFER;
    }
    return status;
}

static int table_query(int id, int argc, char **argv, bool json, struct output *out,
                       struct local_save *save, const char *dest) {
    struct tally tally = {0};
    struct table_options o = {.shape = id == 115, .limit = 12, .chars = 200, .json = json,
                              .tally = id == 117 ? &tally : NULL, .save = save};
    if (!table_options(argc, argv, &o) || (dest && gzip_path(o.path))) return DEFER;
    o.preview_rows = o.log && id == 116 && !save;
    json_auto_t *counts = NULL;
    if (o.tally && o.count) {
        counts = json_object();
        if (!counts) return DEFER;
        tally.counts = counts;
    }
    out->capacity = 8192;
    out->json = o.json;
    if (o.json) {
        append(out, "{\"file\":");
        json_path(out, o.path);
    }
    if (save) {
        save->buffer.json = true;
        save->buffer.pretty = false;
        append(&save->buffer, "{\"file\":");
        json_path(&save->buffer, o.path);
    }
    json_auto_t *rows = json_array();
    if (!rows) return DEFER;
    bool projected = false;
    if (o.log) {
        if (!table_log(&o, rows, &projected, dest)) return DEFER;
        if (o.shape) {
            json_t *sample = json_array_get(rows, 0);
            return table_shape(&o, o.field && sample ? select_value(sample, o.field) : sample, out);
        }
    } else {
        DOCUMENT_INPUT(input, o.path);
        if (input.fd < 0 || (dest && !save_begin(save, dest, input.fd))) return DEFER;
#ifdef COPS_YYJSON
        if (input.size >= ARRAY_MIN_BYTES && array_projection(input, &o, rows, out))
            return o.shape ? 0 : table_rows(&o, rows, true, out);
        struct projection p = {0};
        yyjson_val *root = projection_open(input, &p);
        if (root) {
            yyjson_val *v = projected_path(root, o.field);
            int rc = o.shape ? projected_shape(&o, v, -1, out) : projected_rows(&o, v, rows) ? 0 : DEFER;
            projection_close(&p);
            if (rc != DEFER) return o.shape ? rc : table_rows(&o, rows, true, out);
            if (o.tally) return DEFER;
            o.total = 0;
            json_array_clear(rows);
        }
#endif
        json_auto_t *doc = read_document(input, NULL);
        if (!doc) return DEFER;
        json_t *value = o.field ? select_value(doc, o.field) : doc;
        if (o.shape) return table_shape(&o, value, out);
        if (!json_is_array(value)) return DEFER;
        size_t n = json_array_size(value);
        for (size_t i = 0; i < n && (o.count_all || json_array_size(rows) <= (size_t)o.limit); ++i)
            if (!table_collect(&o, rows, json_array_get(value, o.tail ? n - 1 - i : i))) return DEFER;
    }
    return table_rows(&o, rows, projected, out);
}

static int table_read(int id, int argc, char **argv, bool json, struct output *out) {
    bool compressed = false;
    const char *dest = save_tail(&argc, argv, &compressed);
    LOCAL_SAVE(saved, dest, compressed);
    int status = table_query(id, argc, argv, json, out, saved, dest);
    return dest ? save_projection(saved, out, status) : status;
}
#endif
