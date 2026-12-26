/* Group byte-identical mode, link count, owner and group prefixes.
 * An optional "* Dec 25 18:19" puts each row's padded decimal size at '*'. */
enum { LS_BYTES = 65536, LS_ROWS = 64, LS_STAMP = 13 };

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

/* Keep the space before the name on the row, even when moving the timestamp. */
static size_t ls_size(const char *s, size_t n, size_t stamp) {
    size_t i = 0;
    while (i < n && s[i] == ' ') ++i;
    size_t start = i;
    while (i < n && s[i] >= '0' && s[i] <= '9') ++i;
    return i > start && i + stamp + 1 < n && s[i + stamp] == ' ' ? i : 0;
}

static int ls_pair(const char *s) {
    if (!isdigit((unsigned char)s[0]) || !isdigit((unsigned char)s[1])) return 100;
    return (s[0] - '0') * 10 + s[1] - '0';
}

static bool ls_stamp(const char *s) {
    static const char months[] = "JanFebMarAprMayJunJulAugSepOctNovDec";
    if (s[0] != ' ' || s[4] != ' ' || s[7] != ' ') return false;
    if (s[5] == ' ') {
        if (s[6] < '1' || s[6] > '9') return false;
    } else if (s[5] == '0' || ls_pair(s + 5) > 31) return false;
    /* Older files show a four-digit year instead of HH:MM. */
    if (s[8] == ' ') {
        if (ls_pair(s + 9) >= 100 || ls_pair(s + 11) >= 100) return false;
    } else if (s[10] != ':' || ls_pair(s + 8) > 23 || ls_pair(s + 11) > 59) return false;
    for (size_t i = 0; months[i]; i += 3)
        if (!memcmp(s + 1, months + i, 3)) return true;
    return false;
}

struct ls_group {
    char data[LS_BYTES];
    size_t end[LS_ROWS + 1], count, prefix;
};

static void write_ls(const struct ls_group *g, size_t first, size_t end,
                     const char *stamp, const size_t widths[LS_ROWS]) {
    size_t count = end - first;
    if (!count) return;
    char header[16];
    size_t n = (size_t)snprintf(header, sizeof(header), "@@L%zu\t", count);
    if ((count - 1) * g->prefix >= n + 1 + 8) {
        write_bytes(header, n);
        write_bytes(g->data, g->prefix);
        if (stamp) {
            write_bytes("*", 1);
            write_bytes(stamp, LS_STAMP);
        }
        write_bytes("\n", 1);
        for (size_t i = first; i < end; ++i) {
            size_t start = g->end[i] + g->prefix;
            if (stamp) {
                write_bytes(g->data + start, widths[i]);
                start += widths[i] + LS_STAMP;
            }
            write_bytes(g->data + start, g->end[i + 1] - start);
        }
    } else {
        /* These rows all start with a mode character. No marker needs escaping. */
        write_bytes(g->data + g->end[first], g->end[end] - g->end[first]);
    }
}

static void flush_ls(struct ls_group *g) {
    if (!g->count) return;
    size_t widths[LS_ROWS], first = 0, run = 0;
    const char *stamp = NULL;
    for (size_t i = 0; i <= g->count; ++i) {
        const char *next = NULL;
        if (i < g->count) {
            size_t start = g->end[i] + g->prefix;
            const char *row = g->data + start;
            widths[i] = ls_size(row, g->end[i + 1] - start, LS_STAMP);
            if (widths[i]) next = row + widths[i];
        }
        if (stamp && next && !memcmp(stamp, next, LS_STAMP)) continue;
        /* Each nonempty side costs at most another @@L64 header. Keep the
         * eight-byte margin after paying for those headers and the star. */
        size_t sides = (first < run) + (i < g->count);
        if (stamp && (i - run - 1) * LS_STAMP >= sides * (g->prefix + 7) + 1 + 8 &&
            ls_stamp(stamp)) {
            write_ls(g, first, run, NULL, widths);
            write_ls(g, run, i, stamp, widths);
            first = i;
        }
        run = i;
        stamp = next;
    }
    write_ls(g, first, g->count, NULL, widths);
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
    size_t prefix = ls_prefix(header + at, n - at - 1);
    if (!prefix || prefix > LS_BYTES / count) return 2;
    size_t stamp = 0;
    if (at + prefix != n - 1) {
        if (n - 1 - at - prefix != 1 + LS_STAMP || header[at + prefix] != '*' ||
            !ls_stamp(header + at + prefix + 1)) return 2;
        stamp = LS_STAMP;
    }
    size_t used = 0;
    for (unsigned i = 0; i < count; ++i) {
        if (prefix + stamp >= sizeof(data) - used) return 2;
        memcpy(data + used, header + at, prefix);
        used += prefix;
        size_t len = line_piece(input, data + used, sizeof(data) - used - stamp, getc_unlocked(input));
        if (!len) return 2;
        if (stamp) {
            size_t width = ls_size(data + used, len, 0);
            if (!width) return 2;
            char *pos = data + used + width;
            memmove(pos + stamp, pos, len - width);
            memcpy(pos, header + at + prefix + 1, stamp);
        }
        used += len + stamp;
        if (data[used - 1] != '\n' && (i + 1 != count || getc_unlocked(input) != EOF)) return 2;
    }
    write_bytes(data, used);
    return 0;
}
