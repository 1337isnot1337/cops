/* Group only byte-identical mode, link count, owner and group prefixes.
 * Unrecognized metadata and oversize records pass through literally. */
enum { LS_BYTES = 65536, LS_ROWS = 64 };

static bool ls_name(unsigned char c) {
    return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') ||
           (c >= '0' && c <= '9') || c == '_' || c == '.' || c == '-';
}

static size_t ls_prefix(const char *s, size_t n) {
    if (n < 17 || !s[0] || !strchr("bcdlps-", s[0])) return 0;
    size_t i = 1;
    for (; i < 10; ++i)
        if (!s[i] || !strchr("rwxstST-", s[i])) return 0;
    if (s[i] && strchr(".+@", s[i])) ++i;
    if (s[i] != ' ') return 0;
    while (i < n && s[i] == ' ') ++i;
    size_t start = i;
    while (i < n && s[i] >= '0' && s[i] <= '9') ++i;
    if (start == i) return 0;
    for (unsigned field = 0; field < 2; ++field) {
        if (i == n || s[i] != ' ') return 0;
        while (i < n && s[i] == ' ') ++i;
        start = i;
        while (i < n && ls_name((unsigned char)s[i])) ++i;
        if (start == i) return 0;
    }
    return i < n && s[i] == ' ' ? i + 1 : 0;
}

struct ls_group {
    char data[LS_BYTES];
    size_t end[LS_ROWS + 1], count, prefix;
};

static void flush_ls(struct ls_group *g) {
    if (!g->count) return;
    char header[16];
    size_t n = (size_t)snprintf(header, sizeof(header), "@@L%zu\t", g->count);
    if ((g->count - 1) * g->prefix >= n + 1 + 8) {
        write_bytes(header, n);
        write_bytes(g->data, g->prefix);
        write_bytes("\n", 1);
        for (size_t i = 0; i < g->count; ++i) {
            size_t start = g->end[i] + g->prefix;
            write_bytes(g->data + start, g->end[i + 1] - start);
        }
    } else {
        /* These rows all start with a mode character. No marker needs escaping. */
        write_bytes(g->data, g->end[g->count]);
    }
    g->count = 0;
}

static int pack_ls(FILE *input) {
    struct ls_group g = {0};
    char row[LS_BYTES + 1];
    size_t n;
    while (!closed_pipe && (n = line_piece(input, row, sizeof(row), getc_unlocked(input)))) {
        size_t prefix = n <= LS_BYTES ? ls_prefix(row, n) : 0;
        if (prefix == n) prefix = 0; /* Keep an unterminated, empty suffix literal. */
        if (g.count && (!prefix || g.count == LS_ROWS || g.end[g.count] + n > LS_BYTES ||
                        g.prefix != prefix || memcmp(g.data, row, prefix)))
            flush_ls(&g);
        if (prefix) {
            g.prefix = prefix;
            size_t used = g.end[g.count];
            memcpy(g.data + used, row, n);
            g.end[++g.count] = used + n;
        } else {
            literal(row, n);
            if (n == sizeof(row) && row[n - 1] != '\n') copy_line(input, getc_unlocked(input));
        }
    }
    flush_ls(&g);
    return ferror(input) || (fflush(stdout) && !closed_pipe) ? 2 : 0;
}

static int unpack_ls(FILE *input) {
    char header[LS_BYTES + 8], data[LS_BYTES];
    size_t n = line_piece(input, header, sizeof(header), getc_unlocked(input)), at = 0;
    unsigned count = number(header, n, &at);
    if (count < 2 || count > LS_ROWS || at + 2 >= n ||
        header[at++] != '\t' || header[n - 1] != '\n') return 2;
    size_t prefix = n - at - 1;
    if (prefix > LS_BYTES / count || ls_prefix(header + at, prefix) != prefix) return 2;
    size_t used = 0;
    for (unsigned i = 0; i < count; ++i) {
        if (prefix >= sizeof(data) - used) return 2;
        memcpy(data + used, header + at, prefix);
        used += prefix;
        size_t len = line_piece(input, data + used, sizeof(data) - used, getc_unlocked(input));
        if (!len) return 2;
        used += len;
        if (data[used - 1] != '\n' && (i + 1 != count || getc_unlocked(input) != EOF)) return 2;
    }
    write_bytes(data, used);
    return 0;
}
