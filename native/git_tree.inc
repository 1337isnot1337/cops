/* Match the compact path templates in cops_brief. Prefix and suffix
 * lengths are byte offsets, but display costs count Unicode characters. */
struct tree_path {
    char *text;
    size_t size;
};

struct tree_options {
    const char *match;
    long skip, limit;
    bool paged;
};

static int tree_option(struct tree_options *o, int argc, char **argv, int *i) {
    const char *value = numeric_option(argc, argv, i, 'n', "--limit");
    long *target = &o->limit;
    if (!value) {
        value = numeric_option(argc, argv, i, 's', "--skip");
        target = &o->skip;
    }
    if (!value) return 0;
    if (!strcmp(value, "0")) *target = 0;
    else if (!positive(value, target)) return -1;
    o->paged = true;
    return 1;
}

static bool tree_literal(struct output *out, char *s) {
    if (*s && *s != '"' && py_printable(s)) append(out, "%s\n", s);
    else {
        struct output quoted = {0};
        write_json_string(&quoted, s);
        if (quoted.overflow) return false;
        render_ascii_json(out, quoted.bytes);
        append(out, "\n");
    }
    return !out->overflow;
}

static size_t tree_cost(const struct output *out, size_t offset) {
    const char *p = (out->large ? out->large : out->bytes) + offset;
    return render_chars(p) + 3 * block_newlines(p, out->size - offset);
}

static bool tree_group(struct tree_path *rows, size_t count, unsigned depth, struct output *out) {
    char *first = rows[0].text;
    if (count == 1) return tree_literal(out, first);
    size_t size = rows[0].size, prefix = size, suffix = size;
    bool plain = false;
    for (size_t i = 0; i < count; ++i) {
        char *name = rows[i].text;
        if (*name == '"' || !py_printable(name) || strstr(name, "…")) plain = true;
        if (i == 0) continue;
        size_t j = 0;
        while (j < prefix && first[j] == name[j]) ++j;
        prefix = j;
        j = 0;
        while (j < suffix && j < rows[i].size && first[size - j - 1] == name[rows[i].size - j - 1]) ++j;
        suffix = j;
    }
    while (prefix && (first[prefix] & 0xc0) == 0x80) --prefix;
    for (size_t i = 0; i < count; ++i)
        if (suffix > rows[i].size - prefix) suffix = rows[i].size - prefix;
    while (suffix && (first[size - suffix] & 0xc0) == 0x80) --suffix;
    size_t common = render_chars(first) - render_chars(first + prefix) + render_chars(first + size - suffix);
    bool compress = !plain && common * (count - 1) >= 12 + 3 * count;
    size_t initial = out->size;
    if (compress) append(out, "%.*s…%s\n", (int)prefix, first, first + size - suffix);
    for (size_t i = 0; i < count; ++i) {
        char *p = rows[i].text;
        if (!compress) {
            if (!tree_literal(out, p)) return false;
            continue;
        }
        append(out, "\t");
        size_t end = rows[i].size - suffix;
        char saved = p[end];
        p[end] = 0;
        bool ok = tree_literal(out, p + prefix);
        p[end] = saved;
        if (!ok) return false;
    }
    if (count < 4 || depth >= 5) return true;
    /* Compare with splitting adjacent families at the first differing
     * codepoint. The original order is preserved on both paths. */
    struct output split = {.capacity = 8192};
    for (size_t i = 0; i < count;) {
        const unsigned char *p = (const unsigned char *)rows[i].text + prefix;
        unsigned point = *p ? path_point(&p) : 0;
        size_t next = i + 1;
        for (; next < count; ++next) {
            p = (const unsigned char *)rows[next].text + prefix;
            if ((*p ? path_point(&p) : 0) != point) break;
        }
        if (!tree_group(rows + i, next - i, depth + 1, &split)) {
            free(split.large);
            return false;
        }
        i = next;
    }
    if (tree_cost(&split, 0) < tree_cost(out, initial)) {
        out->size = initial;
        append(out, "%s", split.large ? split.large : split.bytes);
    }
    free(split.large);
    return !out->overflow;
}

static int git_tree(char *data, size_t len, const char *match, bool json, struct output *out) {
    if (len && data[len - 1]) return DEFER;
    struct tree_path *rows = NULL;
    size_t count = 0, capacity = 0, dir = 0;
    bool first = true;
    int rc = DEFER;
    if (json) append(out, "{\"paths\":[");
    for (char *p = data; p < data + len; ) {
        char *name = p;
        size_t n = strlen(name);
        p += n + 1;
        if (match && !strstr(name, match)) continue;
        if (!valid_utf8(name)) goto done;
        if (json) {
            if (!first) append(out, ",");
            write_json_string(out, name);
            first = false;
            continue;
        }
        size_t prefix = git_dir_prefix(name);
        if (count && (dir != prefix || memcmp(name, rows[0].text, dir))) {
            if (!tree_group(rows, count, 0, out)) goto done;
            count = 0;
        }
        dir = prefix;
        if (count == capacity) {
            capacity = capacity ? 2 * capacity : 32;
            struct tree_path *next = realloc(rows, capacity * sizeof(*rows));
            if (!next) goto done;
            rows = next;
        }
        rows[count++] = (struct tree_path){name, n};
    }
    if (count && !tree_group(rows, count, 0, out)) goto done;
    if (json) append(out, "]}\n");
    rc = 0;
done:
    free(rows);
    return rc;
}

/* Select a contiguous span of the original NUL-delimited input. The
 * template formatter then sees just the matching names inside that page. */
static int tree_page(char *data, size_t len, const struct tree_options *o, bool limited, struct output *out) {
    if (len && data[len - 1]) return DEFER;
    char *end = data + len, *start = data, *stop = end;
    long total = 0;
    if (o->paged) {
        start = stop = end;
        for (char *p = data; p < end; p += strlen(p) + 1) {
            if (o->match && !strstr(p, o->match)) continue;
            if (total == o->skip) start = p;
            if (total - o->skip == o->limit) stop = p;
            ++total;
        }
        if (!out->json) append(out, "%ld path%s\n", total, total == 1 ? "" : "s");
    }
    if (git_tree(start, (size_t)(stop - start), o->match, out->json, out) || out->overflow) return DEFER;
    if (out->json) out->size -= 2;  /* final brace and newline */
    if (o->paged) {
        if (out->json) append(out, ",\"total\":%ld", total);
        if (o->limit && total - o->skip > o->limit)
            append(out, out->json ? ",\"next\":%ld" : "+ -s %ld\n", o->skip + o->limit);
    }
    if (limited) append(out, out->json ? ",\"possibly_incomplete\":true" : "[GitHub file limit reached]\n");
    if (out->json) append(out, "}\n");
    return 0;
}
