/* Keys are canonical scalar JSON or unquoted category markers. Retain one
 * counter per distinct group, never full records. */
struct tally {
    json_t *counts;
    json_int_t total;
    size_t bytes;
    struct output key;
};

static bool tally_increment(struct tally *t, const char *key) {
    json_t *count = json_object_get(t->counts, key);
    if (count) return !json_integer_set(count, json_integer_value(count) + 1);
    t->bytes += strlen(key) + 1;
    if (t->bytes > 8 * 1024 * 1024 || json_object_size(t->counts) >= 100000) return false;
    return !json_object_set_new(t->counts, key, json_integer(1));
}

static bool tally_item(const struct table_options *o, json_t *item) {
    struct tally *t = o->tally;
    ++t->total;
    if (!o->count) return true;
    json_t *v = select_value(item, o->columns[0]);
    if (!v) return tally_increment(t, "<missing>");
    if (json_is_array(v)) return tally_increment(t, "<array>");
    if (json_is_object(v)) return tally_increment(t, "<object>");
    t->key.size = 0;
    return render_value(&t->key, v, true, 0) && tally_increment(t, t->key.bytes);
}

#ifdef COPS_YYJSON
static bool tally_projected(const struct table_options *o, yyjson_val *item) {
    struct tally *t = o->tally;
    ++t->total;
    if (!o->count) return true;
    yyjson_val *v = projected_path(item, o->columns[0]);
    if (!v) return tally_increment(t, "<missing>");
    if (yyjson_is_arr(v)) return tally_increment(t, "<array>");
    if (yyjson_is_obj(v)) return tally_increment(t, "<object>");
    if (yyjson_is_str(v)) {
        if (strlen(yyjson_get_str(v)) != yyjson_get_len(v)) return false;
        t->key.size = 0;
        write_json_string(&t->key, yyjson_get_str(v));
        if (t->key.overflow) return false;
    } else if (!projection_scalar(t->key.bytes, v)) return false;
    return tally_increment(t, t->key.bytes);
}
#endif

struct value_count {
    const char *key;
    json_int_t count;
    size_t order;
};

static int by_frequency(const void *a, const void *b) {
    const struct value_count *x = a, *y = b;
    if (x->count != y->count) return x->count > y->count ? -1 : 1;
    return (x->order > y->order) - (x->order < y->order);
}

static int render_tally(const struct table_options *o, struct output *out) {
    const struct tally *t = o->tally;
    if (o->json) append(out, ",\"total\":%" JSON_INTEGER_FORMAT, t->total);
    else append(out, "%" JSON_INTEGER_FORMAT "%s\n", t->total, !o->count ? "" : t->total == 1 ? " row" : " rows");
    if (!o->count) {
        if (o->json) append(out, "}\n");
        return 0;
    }
    size_t n = json_object_size(t->counts);
    struct value_count *groups = n ? calloc(n, sizeof(*groups)) : NULL;
    if (n && !groups) return DEFER;
    const char *key;
    json_t *count;
    size_t i = 0;
    json_object_foreach(t->counts, key, count) {
        groups[i] = (struct value_count){key, json_integer_value(count), i};
        ++i;
    }
    if (n > 1) qsort(groups, n, sizeof(*groups), by_frequency);
    if (o->json) {
        append(out, ",\"field\":");
        write_json_string(out, o->columns[0]);
        append(out, ",\"groups\":[");
    }
    size_t take = n < (size_t)o->limit ? n : (size_t)o->limit;
    for (i = 0; i < take && !out->overflow; ++i) {
        key = groups[i].key;
        size_t keep = prefix_bytes(key, (size_t)o->chars);
        if (o->json) {
            append(out, "%s{\"count\":%" JSON_INTEGER_FORMAT, i ? "," : "", groups[i].count);
            if (*key == '<') append(out, ",\"type\":\"%.*s\"}", (int)strlen(key) - 2, key + 1);
            else if (key[keep]) {
                json_auto_t *preview = json_preview(key, keep, render_chars(key));
                append(out, ",\"value\":");
                if (!preview || !render_value(out, preview, true, 0)) {
                    free(groups);
                    return DEFER;
                }
                append(out, "}");
            }
            else append(out, ",\"value\":%s}", key);
        } else append(out, "%" JSON_INTEGER_FORMAT "\t%.*s%s\n", groups[i].count,
                      (int)keep, key, key[keep] ? "…" : "");
    }
    free(groups);
    if (o->json) append(out, "],\"more\":%zu}\n", n - take);
    else if (n > take) append(out, "+%zu %s\n", n - take, n - take == 1 ? "group" : "groups");
    return 0;
}
