#define _POSIX_C_SOURCE 200809L
#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <poll.h>
#include <signal.h>
#include <spawn.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;

/* Pack consecutive context ranges or sparse numbered matches. Headers
 * describe the number of original rows restored by the group. */
struct row {
    char *data;
    size_t length, path, body;
    unsigned num;
    char sep;
};
struct group {
    struct row rows[64];
    size_t size, bytes;
};

static unsigned number(const char *s, size_t length, size_t *at) {
    size_t i = *at;
    if (i >= length || s[i] < '1' || s[i] > '9') return 0;
    unsigned v = 0;
    while (i < length && s[i] >= '0' && s[i] <= '9') {
        unsigned digit = (unsigned)(s[i++] - '0');
        if (v > (UINT_MAX - digit) / 10) return 0;
        v = v * 10 + digit;
    }
    *at = i;
    return v;
}

/* A filename like build-2-old.jsonl can look like a numbered context
 * row. Look for an extension before the next separator, skipping the
 * whole suffix when it belongs to the path. */
static size_t filename_end(const char *data, size_t length, size_t start) {
    size_t ext = 0;
    for (size_t i = start; i < length; ++i) {
        unsigned char c = (unsigned char)data[i];
        if (c == '.') ext = i + 1;
        else if (c == '/') ext = 0;
        else if (ext && i > ext && (c == ':' || c == '-')) return i;
        else if (c == ':' || c <= ' ' || c == '"' || c == '{') break;
    }
    return 0;
}

static bool parse(struct row *r) {
    bool extension = false;
    for (size_t i = 0; i < r->length; ++i) {
        if (r->data[i] == '/') extension = false;
        if (r->data[i] == '.') extension = true;
        if (i && r->data[i - 1] != '-' && r->data[i - 1] != ':') continue;
        /* Stop at the beginning of an unnumbered hit or JSON context.
         * Numbers inside the source belong to the body. */
        size_t end = i;
        unsigned n = number(r->data, r->length, &end);
        char sep = end < r->length ? r->data[end] : 0;
        if (!n || (sep != ':' && sep != '-') || (i && (i == 1 || r->data[i - 1] != sep))) {
            if (i && (r->data[i - 1] == ':' || r->data[i] == '{')) return false;
            continue;
        }
        if (sep == '-' && !extension) {
            size_t path = filename_end(r->data, r->length, end + 1);
            if (path) {
                extension = true;
                i = path;
                continue;
            }
        }
        r->num = n;
        r->sep = sep;
        r->path = i ? i - 1 : 0;
        r->body = end + 1;
        return true;
    }
    return false;
}

/* Ordinary rg output has no numbers when stdout is a pipe. Require a
 * path-like prefix so that arbitrary labels in a single file stay visible. */
static bool plain_match(struct row *r) {
    if ((unsigned char)r->data[0] <= ' ') return false;
    bool path = false;
    for (size_t i = 0; i < r->length; ++i) {
        unsigned char c = (unsigned char)r->data[i];
        if (c < 32 || c == 127) break;
        if (c == '/' || c == '.') path = true;
        /* A dash may be part of the filename. Keep the first possible
         * boundary as a grouping key until a hit confirms the full path. */
        if (path && !r->path && (c == '-' || c == ':')) r->path = i;
        if (c == '-' && i + 1 < r->length && r->data[i + 1] == '{') break;
        if (c == ':') {
            if (!path) return false;
            r->body = i + 1;
            r->sep = ':';
            return true;
        }
    }
    return r->path != 0;
}

/* Let rg observe a closed reader and return its own exit status. */
static volatile sig_atomic_t closed_pipe;
static bool running_child, write_failed;

static void path_pipe_closed(int signo) {
    (void)signo;
    closed_pipe = 1;
}

static void write_bytes(const char *p, size_t n) {
    if (!closed_pipe && fwrite(p, 1, n, stdout) != n && !closed_pipe) {
        if (!running_child) exit(2);
        /* Stop reading, close the pipe and reap the child before reporting the error. */
        write_failed = true;
        closed_pipe = 1;
    }
}

static void literal(const char *p, size_t n) {
    if (n >= 2 && !memcmp(p, "@@", 2)) write_bytes("@", 1);
    write_bytes(p, n);
}

static void flush_paths(struct group *g, size_t prefix);
static void flush_plain(struct group *g);
static size_t line_piece(FILE *input, char *buf, size_t size, int first);
static bool copy_line(FILE *input, int first);

/* Reprint the path at least every 64 source rows, even for many short windows. */
struct range_path {
    size_t length, rows, radius;
    char name[65536];
};

/* A long window can fill later groups without another hit. Such a frame may
 * repeat the path of the preceding context frame, which contained one. */
static struct range_path context_path;
/* At most one immediately adjacent frame may omit the same filename. */
static bool named_context;

static bool known_context(const char *path, size_t n) {
    return n && n == context_path.length && !memcmp(path, context_path.name, n);
}

static void remember_context(const char *path, size_t n) {
    memcpy(context_path.name, path, n);
    context_path.length = n;
}

static bool same_body(const struct row *r) {
    size_t size = r->length - r->body;
    return size == r[1].length - r[1].body &&
           !memcmp(r->data + r->body, r[1].data + r[1].body, size);
}

static void output_range(struct row *first, size_t count, bool only_matches, struct range_path *previous) {
    struct row *last = first + count - 1;
    char header[1024] = "@@";
    bool have_match = false;
    bool equal = only_matches && count > 1;
    size_t prefixes = 0, leading = count, trailing = 0;
    for (size_t i = 0; i < count; ++i) {
        prefixes += first[i].body;
        if (equal && i && !same_body(&first[i - 1])) equal = false;
        if (first[i].sep == ':') {
            if (leading == count) leading = i;
            trailing = count - i - 1;
        }
    }
    /* With equal margins the hit list and width determine both endpoints. */
    size_t radius = leading == trailing ? leading : 0;
    bool repeat = first->path && first->path == previous->length && previous->rows + count <= 64 &&
                  !memcmp(first->data, previous->name, first->path);
    int len = radius ? 2 : snprintf(header, sizeof(header), "@@%u-%u:%s", first->num, last->num,
                                    equal ? "=" : only_matches ? "*" : "");
    for (size_t i = 0; !only_matches && i < count; ++i) {
        struct row *r = &first[i];
        if (r->sep != ':') continue;
        len += snprintf(header + len, sizeof(header) - (size_t)len, "%s%u",
                        have_match ? "," : "", r->num);
        have_match = true;
        /* A pair costs the same in list form. Keep its original spelling. */
        if (i + 2 < count && r[1].sep == ':' && r[2].sep == ':') {
            while (i + 1 < count && first[i + 1].sep == ':') ++i;
            len += snprintf(header + len, sizeof(header) - (size_t)len, "-%u", first[i].num);
        }
    }
    if (radius && (!repeat || previous->radius != radius))
        len += snprintf(header + len, sizeof(header) - (size_t)len, "±%zu", radius);
    /* 64 decimal unsigned IDs, commas and the range fit in header. */
    size_t saved = prefixes + (equal ? (count - 1) * (first->length - first->body) : 0);
    bool packed = saved >= (size_t)len + 1 + (repeat ? 0 : 1 + first->path) + 8;
    if (packed) {
        write_bytes(header, (size_t)len);
        if (!repeat) {
            write_bytes("\t", 1);
            write_bytes(first->data, first->path);
            memcpy(previous->name, first->data, first->path);
            previous->length = first->path;
            previous->rows = 0;
        }
        previous->rows += count;
        previous->radius = radius;
        write_bytes("\n", 1);
    } else previous->length = 0;
    for (size_t i = 0; i < count; ++i) {
        struct row *r = &first[i];
        if (!packed) literal(r->data, r->length);
        else if (!equal || !i) write_bytes(r->data + r->body, r->length - r->body);
        free(r->data);
    }
}

static bool share_code(const struct row *rows, size_t count);

static void flush(struct group *g, bool only_matches, struct range_path *previous) {
    if (!g->size) return;
    struct row *first = g->rows;
    if (!first->num) {
        previous->length = 0;
        flush_plain(g);
        return;
    }
    named_context = false;
    if (first[g->size - 1].num - first->num != g->size - 1 &&
        (first->path || share_code(first, g->size))) {
        previous->length = 0;
        flush_paths(g, first->path ? first->path + 1 : 0);
        return;
    }
    /* When a single file offers no savings across gaps, keep the old
     * independent dense ranges instead of adding a sparse header. */
    for (size_t i = 0; i < g->size;) {
        size_t end = i + 1;
        while (end < g->size && first[end].num == first[end - 1].num + 1) ++end;
        output_range(first + i, end - i, only_matches, previous);
        i = end;
    }
    g->size = g->bytes = 0;
}

/* At the buffer limit, keep an unfinished single-file range intact.
 * Plain context rows may need the upcoming match to establish their
 * path, e.g. to distinguish lib.c from lib.c-old.c. */
static void split_group(struct group *g, const struct row *incoming, bool only_matches,
                        struct range_path *previous) {
    size_t cut = g->size, bytes = 0;
    if (incoming->num) {
        while (cut && !incoming->path && incoming->num - g->rows[cut - 1].num == g->size - cut + 1)
            bytes += g->rows[--cut].length;
    } else {
        while (cut && g->rows[cut - 1].path) {
            const struct row *r = &g->rows[--cut];
            bytes += r->length;
            if (r->body == r->path + 1) {
                cut = 0;
                break;
            }
        }
    }
    if (!cut || cut == g->size || bytes + incoming->length > 65536) {
        flush(g, only_matches, previous);
        return;
    }
    size_t pending = g->size - cut;
    g->size = cut;
    flush(g, only_matches, previous);
    memmove(g->rows, g->rows + cut, pending * sizeof(*g->rows));
    g->size = pending;
    g->bytes = bytes;
}

static int pack(FILE *input) {
    char data[65536];
    size_t length;
    struct group g = {0};
    struct range_path previous;
    previous.length = previous.rows = 0;
    bool only_matches = true;
    while (!closed_pipe && (length = line_piece(input, data, sizeof(data), getc_unlocked(input)))) {
        struct row row = {.data = data, .length = length};
        /* A final "file:17:" has no bytes to stand for its body in a range. */
        bool large = length == sizeof(data) && data[length - 1] != '\n';
        bool match = !large && (parse(&row) || plain_match(&row)) && row.body < row.length;
        bool gap = length == 3 && !memcmp(data, "--\n", 3);
        bool join = gap && g.size && !g.rows[0].num && g.rows[g.size - 1].path &&
                    g.size + 1 < 64 && g.bytes + length < 65536;
        if (g.size && !join) {
            struct row *last = &g.rows[g.size - 1];
            bool adjacent = last->num && last->num - g.rows[0].num == g.size - 1 &&
                            last->num < UINT_MAX && row.num == last->num + 1;
            bool sparse = !last->num ? !row.num :
                          only_matches && row.sep == ':' && row.num > last->num;
            if (!match || row.path != g.rows[0].path || memcmp(data, g.rows[0].data, row.path) ||
                (!adjacent && !sparse))
                flush(&g, only_matches, &previous);
            else if (g.size == 64 || g.bytes + row.length > 65536)
                split_group(&g, &row, only_matches, &previous);
        }
        if (!match && !join) {
            named_context = false;
            if (gap) context_path.length = 0;
            else previous.length = 0;
            literal(data, length);
            if (large && !closed_pipe) copy_line(input, getc_unlocked(input));
        } else {
            row.data = malloc(length);
            if (!row.data) {
                flush(&g, only_matches, &previous);
                return 2;
            }
            memcpy(row.data, data, length);
            only_matches = (!g.size || only_matches) && row.sep == ':';
            g.rows[g.size++] = row;
            g.bytes += row.length;
        }
    }
    flush(&g, only_matches, &previous);
    return ferror(input) || (fflush(stdout) && !closed_pipe) ? 2 : 0;
}

/* Keep a dash on empty rows and before punctuation used by the format. */
static bool context_escape(char c) {
    return c == ':' || c == '-' || c == '@' || c == '\n';
}

enum { CODE_PREFIX = 128 };

static bool code_byte(unsigned char c) {
    return c == '\t' || (c >= ' ' && c < 127 && c != '*');
}

/* In a sparse numbered frame, *N followed by a template applies to
 * exactly N rows. Stop at a word boundary and leave identical bodies
 * for the cheaper list of line numbers. */
static size_t code_prefix(const struct row *rows, size_t count, size_t *width) {
    if (count < 4) return 0;
    const char *code = rows->data + rows->body;
    size_t common = 0, indent = 0, best = 0, score = 0;
    while (common < CODE_PREFIX && common + 1 < rows->length - rows->body &&
           code_byte((unsigned char)code[common])) ++common;
    while (indent < common && (code[indent] == ' ' || code[indent] == '\t')) ++indent;
    /* An unindented keyword like "def " often costs nothing extra after
     * the line number's colon. Require a second word or punctuation. */
    size_t word = 0;
    while (word < common && isalnum((unsigned char)code[word])) ++word;
    for (size_t i = 0; i < count; ++i) {
        const struct row *r = &rows[i];
        if (i + 1 < count && same_body(r)) break;
        size_t n = 0;
        while (n < common && n + 1 < r->length - r->body && code[n] == r->data[r->body + n]) ++n;
        while (n > indent && !strchr(" ([{_.,:=", code[n - 1])) --n;
        if (n < indent + 4 || n <= word + 1) break;
        common = n;
        /* Whitespace alone rarely saves tokens. Require enough nonblank
         * repeats to pay for a separate header even for a short keyword. */
        size_t saving = i * (common - indent + 2);
        if (i >= 3 && saving >= 36 && saving > score) {
            score = saving;
            best = i + 1;
            *width = common;
        }
    }
    return best;
}

/* Without a filename there is no path saving to pay for a header.
 * Require repeated code to cover the extra row. */
static bool share_code(const struct row *rows, size_t count) {
    size_t saved = 0;
    for (size_t i = 0; i + 1 < count; ++i) {
        size_t width, n = code_prefix(rows + i, count - i, &width);
        if (n) {
            saved += (n - 1) * width - 8;
            i += n - 1;
        } else if (same_body(rows + i) && rows[i].length - rows[i].body >= 12) {
            /* Discount indentation and long dividers. */
            const struct row *r = rows + i;
            for (size_t j = r->body + 1; j < r->length; ++j)
                saved += r->data[j] != r->data[j - 1];
        }
        if (saved >= 56) return true;
    }
    return false;
}

/* Plain hits use @@count:path. A space keeps ':' on hits and a blank
 * row stands for "--\n" between windows. A tab introduces a directory
 * prefix ending in '/' or a numbered match prefix ending in ':'. */
static void output_paths(struct row *rows, size_t count, size_t prefix, char marker) {
    char header[32];
    size_t length = (size_t)snprintf(header, sizeof(header), "@@%zu%c", count, marker);
    size_t saved = (count - 1) * prefix;
    if (marker == ' ') {
        for (size_t i = 1; i < count; ++i)
            if (!rows[i].path) saved = saved - prefix + 2;
    }
    bool packed = (rows->num && !prefix) || saved >= length + 1 + 8;
    bool repeat = marker == ' ' && named_context && known_context(rows[0].data, prefix);
    named_context = packed && marker == ' ' && !repeat;
    if (packed) {
        if (named_context) remember_context(rows[0].data, prefix);
        write_bytes(header, length - repeat);
        if (!repeat) write_bytes(rows[0].data, prefix - (marker == ':'));
        write_bytes("\n", 1);
    }
    size_t shared = 0, left = 0;
    for (size_t i = 0; i < count; ++i) {
        struct row *row = &rows[i];
        if (packed && marker == ' ' && !row->path) write_bytes("\n", 1);
        else if (packed) {
            /* A bare ':' continues the previous hit on the next line. */
            size_t skip = i && row->num && row->num == rows[i - 1].num + 1 ? row->body - 1 : prefix;
            if (row->num && !left && (left = code_prefix(row, count - i, &shared))) {
                int len = snprintf(header, sizeof(header), "*%zu\t", left);
                write_bytes(header, (size_t)len);
                write_bytes(row->data + row->body, shared);
                write_bytes("*\n", 2);
            }
            if (left) {
                write_bytes(row->data + skip, row->body - skip);
                write_bytes(row->data + row->body + shared, row->length - row->body - shared);
                --left;
                free(row->data);
                continue;
            }
            /* A gap already costs a line number. For consecutive hits,
             * share only longer bodies to pay for the extra digits. */
            while (row->num && skip == prefix && i + 1 < count &&
                   row->length - row->body >= (row[1].num == row->num + 1 ? 12u : 4u) &&
                   same_body(row)) {
                write_bytes(row->data + prefix, row->body - 1 - prefix);
                write_bytes(",", 1);
                free(row->data);
                row = &rows[++i];
            }
            if (marker == ' ' && row->data[skip] == '-' && !context_escape(row->data[skip + 1])) ++skip;
            write_bytes(row->data + skip, row->length - skip);
        } else literal(row->data, row->length);
        free(row->data);
    }
}

/* Ignore a trailing decimal count, but never move an extension across
 * a colon in a literal basename. A zero length declines the shorthand. */
static size_t stem_end(const char *s, size_t n) {
    const char *colon = memchr(s, ':', n);
    if (!colon) return n;
    size_t end = (size_t)(colon - s);
    if (end + 1 == n) return 0;
    for (size_t i = end + 1; i < n; ++i)
        if (s[i] < '0' || s[i] > '9') return 0;
    return end;
}

static bool extension(const char *s, size_t n) {
    if (n < 2 || n > 16 || s[0] != '.') return false;
    for (size_t i = 1; i < n; ++i)
        if (!isalnum((unsigned char)s[i])) return false;
    return true;
}

/* In a homogeneous directory listing, put the common filename pieces
 * in one pattern, e.g. tests/test_*.py followed by one stem per row. */
static bool pattern_paths(struct group *g, size_t dir) {
    const char *first = g->rows[0].data;
    if (g->size < 3 || memchr(first, '*', dir)) return false;
    size_t prefix = 0, suffix = 0, ends[64];
    for (size_t i = 0; i < g->size; ++i) {
        struct row *r = &g->rows[i];
        const char *name = r->data + dir;
        size_t n = stem_end(name, r->length - dir - 1);
        if (!n || name[0] == '.') return false;
        for (size_t j = 0; j < n; ++j)
            if (!isalnum((unsigned char)name[j]) && name[j] != '_' && name[j] != '-' && name[j] != '.')
                return false;
        if (!i) {
            size_t dot = n;
            while (dot && name[dot - 1] != '.') --dot;
            if (!dot || !extension(name + dot - 1, n - dot + 1)) return false;
            suffix = n - dot + 1;
            prefix = dir + n - suffix - 1;
        }
        if (n <= suffix) return false;
        ends[i] = dir + n - suffix;
        if (i && memcmp(first + ends[0], r->data + ends[i], suffix)) return false;
        size_t j = dir;
        while (j < prefix && j + 1 < ends[i] && first[j] == r->data[j]) ++j;
        prefix = j;
    }
    while (prefix > dir && first[prefix - 1] != '_' && first[prefix - 1] != '-') --prefix;
    /* A bare listing must pay for the entire header. Even a long suffix
     * like ".example" can be a single token. */
    if (!dir && ((prefix == 0 && g->size < 7) || (g->size == 3 && prefix < 8))) return false;
    if (g->size < 6 && (g->size - 1) * (prefix - dir + suffix) < 16) return false;
    printf("@@%zu\t", g->size);
    write_bytes(first, prefix);
    write_bytes("*", 1);
    write_bytes(first + ends[0], suffix);
    write_bytes("\n", 1);
    for (size_t i = 0; i < g->size; ++i) {
        struct row *r = &g->rows[i];
        write_bytes(r->data + prefix, ends[i] - prefix);
        write_bytes(r->data + ends[i] + suffix, r->length - ends[i] - suffix);
        free(r->data);
    }
    return true;
}

static void flush_paths(struct group *g, size_t prefix) {
    if (g->rows[0].num || !pattern_paths(g, prefix))
        output_paths(g->rows, g->size, prefix, '\t');
    g->size = g->bytes = 0;
}

static bool same_path(const struct row *row, const char *path, size_t n) {
    if (row->length <= n + 1 || memcmp(row->data, path, n)) return false;
    if (row->data[n] == ':') return true;
    /* Keep a second filename like lib.c-old.c:match intact. A space in
     * the suffix suggests source instead, e.g. "lib.py-def read():". */
    return row->data[n] == '-' && (!row->body || (row->body > n + 2 &&
           memchr(row->data + n + 1, ' ', row->body - n - 2)));
}

static void flush_plain(struct group *g) {
    for (size_t i = 0; i < g->size; ) {
        struct row *first = &g->rows[i];
        size_t path = 0;
        /* A context line can contain a colon in its source text. Prefer
         * the shortest path backed by a matching row in this group. */
        for (size_t j = i; first->path && path != first->path && j < g->size; ++j) {
            struct row *r = &g->rows[j];
            if (r->body && (!path || r->body - 1 < path) && same_path(first, r->data, r->body - 1))
                path = r->body - 1;
        }
        if (!first->path) context_path.length = 0;
        bool resumed = !path && context_path.length && same_path(first, context_path.name, context_path.length);
        if (resumed) path = context_path.length;
        bool hit = resumed, context = false;
        size_t end = i, gap = 0;
        while (path && end < g->size) {
            struct row *r = &g->rows[end];
            if (!r->path) {
                /* Another file can begin with this same path and a dash.
                 * Require a hit in the new window before sharing its header. */
                if (resumed || gap || end + 1 == g->size || !same_path(r + 1, first->data, path)) break;
                gap = end;
                context = true;
            } else {
                if (!same_path(r, first->data, path)) break;
                if (r->data[path] == ':') {
                    hit = true;
                    gap = 0;
                } else context = true;
            }
            ++end;
        }
        if (gap) end = gap;
        if (!hit) end = i + 1;
        output_paths(first, end - i, path + !context, context ? ' ' : ':');
        i = end;
    }
    g->size = g->bytes = 0;
}

static void literal_lines(const char *data, size_t n) {
    while (n) {
        const char *lf = memchr(data, '\n', n);
        size_t length = lf ? (size_t)(lf - data) + 1 : n;
        literal(data, length);
        data += length;
        n -= length;
    }
}

/* The explicit LF filter also accepts arbitrary non-path lines. Bound their
 * memory use and leave records too long for a frame as escaped literals. */
static size_t line_piece(FILE *input, char *buf, size_t size, int first) {
    size_t n = 0;
    while (first != EOF) {
        buf[n++] = (char)first;
        if (first == '\n' || n == size) break;
        first = getc_unlocked(input);
    }
    return n;
}

/* Only ripgrep's separator can sit between two ranges sharing a path. */
static bool copy_line(FILE *input, int first) {
    char buf[8192];
    bool start = true;
    while (first != EOF && !closed_pipe) {
        size_t n = line_piece(input, buf, sizeof(buf), first);
        write_bytes(buf, n);
        if (n < sizeof(buf) || buf[n - 1] == '\n') return start && n == 3 && !memcmp(buf, "--\n", 3);
        start = false;
        first = getc_unlocked(input);
    }
    return false;
}

static int path_record(struct group *g, char *data, size_t n, bool complete) {
    size_t prefix = 0;
    bool valid = complete && n > 1 && n <= 65536;
    if (valid) {
        for (size_t i = 0; i + 1 < n; ++i) {
            unsigned char c = (unsigned char)data[i];
            if (c < 32 || c == 127) { valid = false; break; }
            if (c == '/') prefix = i + 1;
        }
        if (prefix + 1 == n || (!prefix && !memchr(data, '.', n))) valid = false;
    }
    if (g->size && (!valid || g->size == 64 || g->bytes + n > 65536 ||
                    g->rows[0].path != prefix || memcmp(g->rows[0].data, data, prefix)))
        flush_paths(g, g->rows[0].path);
    if (!valid) {
        literal_lines(data, n);
    } else {
        char *copy = malloc(n);
        if (!copy) return 2;
        memcpy(copy, data, n);
        g->rows[g->size++] = (struct row){.data = copy, .length = n, .path = prefix};
        g->bytes += n;
    }
    return 0;
}

static int pack_paths(FILE *input, bool line_mode) {
    struct group g = {0};
    int rc = 0;
    if (line_mode) {
        char buf[65536];
        size_t n;
        while (!closed_pipe && (n = line_piece(input, buf, sizeof(buf), getc_unlocked(input)))) {
            bool complete = buf[n - 1] == '\n';
            if ((rc = path_record(&g, buf, n, complete))) break;
            if (!complete && n == sizeof(buf) && !closed_pipe) copy_line(input, getc_unlocked(input));
        }
    } else {
        char *data = NULL;
        size_t capacity = 0;
        ssize_t count;
        while (!closed_pipe && (count = getdelim(&data, &capacity, '\0', input)) >= 0) {
            size_t n = (size_t)count;
            bool complete = n && data[n - 1] == '\0';
            if (complete) data[n - 1] = '\n';
            if ((rc = path_record(&g, data, n, complete))) break;
        }
        free(data);
    }
    if (g.size) flush_paths(&g, g.rows[0].path);
    int failed = ferror(input) || fflush(stdout);
    return rc || (failed && !closed_pipe) ? 2 : 0;
}

static int unpack_paths(FILE *input, unsigned count, const char *prefix, size_t n, char marker) {
    if (count < 2 || count > 64 || !n || (n == 1 && marker != '\t') || prefix[n - 1] != '\n')
        return 2;
    bool plain = marker == ':', context = marker == ' ';
    bool numbered = marker == '\t' && (n == 1 || (n >= 3 && prefix[n - 2] == ':'));
    const char *suffix = NULL;
    size_t suffix_len = 0;
    if (marker == '\t' && !numbered && prefix[n - 2] != '/') {
        const char *star = memchr(prefix, '*', n - 1);
        if (!star) return 2;
        suffix = star + 1;
        suffix_len = n - 1 - (size_t)(suffix - prefix);
        if (!extension(suffix, suffix_len)) return 2;
        n = (size_t)(star - prefix) + 1;
    }
    unsigned previous = 0, left = 0;
    char code[CODE_PREFIX];
    size_t shared = 0;
    bool gap = false, have_hit = context && known_context(prefix, n - 1);
    size_t bytes = 0;
    char name[65537];
    int rc = 0;
    for (unsigned k = 0; k < count; ++k) {
        size_t length = line_piece(input, name, sizeof(name), getc_unlocked(input));
        if (numbered && length && name[0] == '*') {
            size_t at = 1;
            if (left) return 2;
            left = number(name, length, &at);
            if (left < 4 || left > count - k || at + 3 >= length || name[at] != '\t' ||
                name[length - 2] != '*' || name[length - 1] != '\n') return 2;
            shared = length - at - 3;
            if (shared > sizeof(code)) return 2;
            for (size_t i = 0; i < shared; ++i)
                if (!code_byte((unsigned char)name[at + 1 + i])) return 2;
            memcpy(code, name + at + 1, shared);
            length = line_piece(input, name, sizeof(name), getc_unlocked(input));
        }
        if (context && length == 1 && name[0] == '\n') {
            bytes += 3;
            if (!k || gap || k + 1 == count || bytes > 65536) return 2;
            gap = true;
            write_bytes("--\n", 3);
            continue;
        }
        gap = false;
        if (!length || length == sizeof(name) || (!plain && !context && length == 1)) { rc = 2; break; }
        bool implicit = false;
        if (numbered) {
            size_t at = 0, used = 0;
            unsigned lines[64];
            if (name[0] == ':' && previous && previous < UINT_MAX) {
                lines[used++] = ++previous;
            } else {
                for (;;) {
                    unsigned line = number(name, length, &at);
                    if (line <= previous || at == length || used >= count - k) return 2;
                    lines[used++] = previous = line;
                    if (name[at] == ':') break;
                    if (name[at++] != ',') return 2;
                }
            }
            if (used > 1 && (left || name[length - 1] != '\n')) return 2;
            for (size_t j = 0; j < used; ++j) {
                char digits[16];
                size_t len = (size_t)snprintf(digits, sizeof(digits), "%u", lines[j]);
                bytes += n - 1 + len + length - at + (left ? shared : 0);
                if (bytes > 65536) return 2;
                write_bytes(prefix, n - 1);
                write_bytes(digits, len);
                if (left) {
                    write_bytes(":", 1);
                    write_bytes(code, shared);
                    ++at;
                    --left;
                }
                write_bytes(name + at, length - at);
            }
            k += (unsigned)used - 1;
            continue;
        } else if (context) {
            implicit = name[0] != ':' && name[0] != '-';
            if (name[0] == '@' || (length == 1 && !implicit)) return 2;
            if (name[0] == '-' && !context_escape(name[1])) return 2;
            if (name[0] == ':') have_hit = true;
        } else if (!plain && (name[length - 1] != '\n' || memchr(name, '/', length))) {
            rc = 2;
            break;
        }
        bytes += n - 1 + plain + implicit + length + suffix_len;
        if (bytes > 65536) { rc = 2; break; }
        if (suffix) {
            size_t end = stem_end(name, length - 1);
            if (!end) return 2;
            write_bytes(prefix, n - 1);
            write_bytes(name, end);
            write_bytes(suffix, suffix_len);
            write_bytes(name + end, length - end);
            continue;
        }
        write_bytes(prefix, n - 1);
        if (plain) write_bytes(":", 1);
        if (implicit) write_bytes("-", 1);
        write_bytes(name, length);
    }
    if (rc || (context && !have_hit)) return 2;
    if (context) remember_context(prefix, n - 1);
    return 0;
}

#include "context_blocks.inc"
#include "context_ls.inc"

/* A range header already supplies both bounds. A symmetric window starts
 * with its first hit instead. Return the last hit so the caller can add
 * the two margins. Offsets always fit in one 64-row group. */
static unsigned hit_list(const char *data, size_t n, size_t *at, unsigned start, unsigned end, bool hits[64]) {
    unsigned last = 0;
    for (;;) {
        unsigned hit = number(data, n, at);
        if (hit < start || (!end && hit <= last) || *at >= n) return 0;
        last = hit;
        if (data[*at] == '-') {
            ++*at;
            last = number(data, n, at);
            if (last <= hit || *at >= n) return 0;
        }
        if (last - start >= 64 || (end && last > end)) return 0;
        for (unsigned k = hit - start; k <= last - start; ++k) hits[k] = true;
        if (data[*at] != ',') return last;
        ++*at;
    }
}

static int unpack(FILE *input) {
    char data[65537];
    struct range_path previous;
    previous.length = previous.rows = 0;
    int result = 0;
    int first;
    while ((first = getc_unlocked(input)) != EOF) {
        bool follow = named_context;
        named_context = false;
        if (first != '@') {
            if (copy_line(input, first)) context_path.length = 0;
            else previous.length = 0;
            continue;
        }
        int second = getc_unlocked(input);
        if (second != '@') {
            previous.length = 0;
            write_bytes("@", 1);
            copy_line(input, second);
            continue;
        }
        int third = getc_unlocked(input);
        if (third < '1' || third > '9') previous.length = 0;
        if (third == '@') {
            write_bytes("@", 1);
            copy_line(input, third);
            continue;
        }
        if (third == 'L') {
            if ((result = unpack_ls(input))) break;
            continue;
        }
        if (third == '=') {
            char header[16];
            size_t at = 0, n = line_piece(input, header, sizeof(header), getc_unlocked(input));
            unsigned count = number(header, n, &at);
            if (at + 1 != n || header[at] != '\n' || unpack_blocks(input, count)) {
                result = 2;
                break;
            }
            continue;
        }
        size_t n = line_piece(input, data, sizeof(data), third), i = 0;
        if (!n || n == sizeof(data) || data[n - 1] != '\n') { result = 2; break; }
        unsigned start = number(data, n, &i), end = 0;
        if (start && follow && i + 1 == n) {
            previous.length = 0;
            memcpy(data, context_path.name, context_path.length);
            data[context_path.length] = '\n';
            result = unpack_paths(input, start, data, context_path.length + 1, ' ');
            if (result) break;
            continue;
        }
        if (start && i < n && (data[i] == '\t' || data[i] == ':' || data[i] == ' ')) {
            previous.length = 0;
            named_context = data[i] == ' ';
            result = unpack_paths(input, start, data + i + 1, n - i - 1, data[i]);
            if (result) break;
            continue;
        }
        if (!start || i >= n) return 2;
        bool hits[64] = {0}, equal = false;
        unsigned radius = 0;
        size_t next = i;
        if (data[next] == '-') {
            ++next;
            end = number(data, n, &next);
        }
        if (end && next < n && data[next] == ':') {
            if (end < start || end - start >= 64 || next + 1 >= n) return 2;
            i = next + 1;
            if (data[i] == '*' || data[i] == '=') {
                equal = data[i] == '=';
                if (equal && end == start) return 2;
                for (unsigned k = 0; k <= end - start; ++k) hits[k] = true;
                ++i;
            } else if (data[i] != '\t' && data[i] != '\n' && !hit_list(data, n, &i, start, end, hits))
                return 2;
        } else {
            i = 0;
            end = hit_list(data, n, &i, start, 0, hits);
            if (!end) return 2;
            if (i + 1 == n && previous.length) radius = (unsigned)previous.radius;
            else if (i + 2 < n && !memcmp(data + i, "±", 2)) {
                i += 2;
                radius = number(data, n, &i);
            }
            if (!radius || radius > 31 || start <= radius || end > UINT_MAX - radius ||
                end - start + 2 * radius >= 64) return 2;
            start -= radius;
            end += radius;
        }
        if (i >= n || (data[i] != '\t' && data[i] != '\n')) return 2;
        if (data[i] == '\t') {
            previous.length = n - 2 - i;
            previous.rows = 0;
            memcpy(previous.name, data + i + 1, previous.length);
        } else if (!previous.length) { result = 2; break; }
        previous.radius = radius;
        previous.rows += end - start + 1;
        if (previous.rows > 64) { result = 2; break; }
        size_t bytes = 0, length = 0;
        for (unsigned k = 0; k <= end - start; ++k) {
            if (!equal || !k) length = line_piece(input, data, sizeof(data), getc_unlocked(input));
            char sep = k >= radius && hits[k - radius] ? ':' : '-';
            char label[16];
            size_t size = (size_t)snprintf(label, sizeof(label), "%u%c", start + k, sep);
            bytes += previous.length + (previous.length != 0) + size + length;
            if (!length || bytes > 65536 || (equal && data[length - 1] != '\n')) { result = 2; break; }
            if (previous.length) { write_bytes(previous.name, previous.length); write_bytes(&sep, 1); }
            write_bytes(label, size);
            write_bytes(data, length);
        }
        if (result) break;
    }
    return result || ferror(input) || fflush(stdout) ? 2 : 0;
}

/* Return the number of arguments occupied by a recognized file filter. */
static int path_option(const char *arg) {
    static const char *const with_value[] = {"-g", "--glob", "--iglob", "-t", "--type", "-T", "--type-not",
                                             "--sort", "--sortr"};
    if (!strcmp(arg, "--hidden") || !strcmp(arg, "--no-ignore") ||
        !strcmp(arg, "--follow") || !strcmp(arg, "-L")) return 1;
    for (size_t j = 0; j < sizeof(with_value) / sizeof(with_value[0]); ++j) {
        size_t n = strlen(with_value[j]);
        if (strncmp(arg, with_value[j], n)) continue;
        if (!arg[n]) return 2;
        if (n == 2 || arg[n] == '=') return 1;
    }
    return 0;
}

/* rg accepts result flags after a pattern or path. Skip literal operands
 * such as "-e -l" and stop at -- or an option we cannot safely skip. */
static bool file_results(int argc, char **argv) {
    for (int i = 1; i < argc; ++i) {
        const char *s = argv[i];
        if (*s != '-' || !s[1]) continue;
        if (!strcmp(s, "--")) break;
        if (!strcmp(s, "--files") || !strcmp(s, "--files-with-matches") ||
            !strcmp(s, "--files-without-match") || !strcmp(s, "--count") ||
            !strcmp(s, "--count-matches")) return true;
        int words = path_option(s);
        if (words) {
            i += words - 1;
            continue;
        }
        if (!strcmp(s, "--regexp") || !strcmp(s, "--file")) {
            ++i;
            continue;
        }
        if (!strncmp(s, "--regexp=", 9) || !strncmp(s, "--file=", 7) ||
            !strcmp(s, "--no-config") || !strcmp(s, "--fixed-strings") ||
            !strcmp(s, "--ignore-case") || !strcmp(s, "--smart-case")) continue;
        const char *flag = s + 1 + strspn(s + 1, "abinosuvwxzFHILNPSU");
        if (*flag == 'e' || *flag == 'f') {
            if (!flag[1]) ++i;
            continue;
        }
        if (*flag) return *flag == 'c' || *flag == 'l';
    }
    return false;
}

/* Only filename-selection options are valid in this explicitly filename-only
 * mode. Keep mode switches such as --json and --null out of the child stream. */
static bool path_args(int argc, char **argv) {
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (!strcmp(arg, "--")) return true;
        if (*arg != '-') continue;
        int words = path_option(arg);
        if (!words || (words == 2 && ++i == argc)) return false;
    }
    return true;
}

/* posix_spawnp avoids copying the formatter's address space just to run rg.
 * execvp also accepts executable text files without a shebang. Preserve that
 * behavior for a shell wrapper on PATH or an explicit --exec command. */
static int start_child(char **cmd, const int ends[2], pid_t *child) {
    posix_spawn_file_actions_t io;
    if (posix_spawn_file_actions_init(&io)) return 2;
    int err = posix_spawn_file_actions_addclose(&io, ends[0]);
    if (!err) err = posix_spawn_file_actions_adddup2(&io, ends[1], STDOUT_FILENO);
    if (!err && ends[1] != STDOUT_FILENO) err = posix_spawn_file_actions_addclose(&io, ends[1]);
    if (err) {
        posix_spawn_file_actions_destroy(&io);
        return 2;
    }
    err = posix_spawnp(child, cmd[0], &io, NULL, cmd, environ);
    posix_spawn_file_actions_destroy(&io);
    if (!err) return 0;
    if (err != ENOEXEC) {
        errno = err;
        perror(cmd[0]);
        return err == ENOENT ? 127 : 126;
    }
    *child = fork();
    if (!*child) {
        close(ends[0]);
        if (dup2(ends[1], STDOUT_FILENO) < 0) _exit(2);
        if (ends[1] != STDOUT_FILENO) close(ends[1]);
        execvp(cmd[0], cmd);
        int code = errno == ENOENT ? 127 : 126;
        perror(cmd[0]);
        _exit(code);
    }
    return *child < 0 ? 2 : 0;
}

int main(int argc, char **argv) {
    const char *base = strrchr(argv[0], '/');
    base = base ? base + 1 : argv[0];
    bool help = argc == 2 && !strcmp(argv[1], "--help");
    if (!strcmp(base, "Decode")) {
        if (help) {
            puts("Decode < packed restores original bytes.");
            return 0;
        }
        if (argc == 1) return unpack(stdin);
        fputs("usage: Decode < packed\n", stderr);
        return 2;
    }
    bool run_ls = !strcmp(base, "List");
    const char *mode = run_ls ? "--ls" : (argc > 1 ? argv[1] : "");
    int first = 2;
    if (!strcmp(base, "Paths") || !strcmp(base, "Blocks")) {
        bool filenames = !strcmp(base, "Paths");
        if (help) {
            puts(filenames ? "Paths [CMD] packs filename lines (default stdin). Decode restores." :
                             "Blocks [CMD] folds repeated lines (default stdin). Decode restores.");
            return 0;
        }
        mode = filenames ? "--pack-paths" : "--blocks";
        first = 1;
    }
    if (argc == first && !strcmp(mode, "--pack")) return pack(stdin);
    if (argc == first && !strcmp(mode, "--unpack")) return unpack(stdin);
    bool paths = !strcmp(mode, "--paths");
    bool line_mode = !strcmp(mode, "---") || !strcmp(mode, "--pack-paths");
    bool blocks = !strcmp(mode, "----") || !strcmp(mode, "--blocks");
    bool listing = !strcmp(mode, "--ls");
    bool explicit_cmd = !strcmp(mode, "--exec");
    if (listing && !run_ls && argc == first)
        return signal(SIGPIPE, path_pipe_closed) == SIG_ERR ? 2 : pack_ls(stdin);
    if (blocks && argc == first)
        return signal(SIGPIPE, path_pipe_closed) == SIG_ERR ? 2 : pack_blocks(stdin);
    if (line_mode && argc == first)
        return signal(SIGPIPE, path_pipe_closed) == SIG_ERR ? 2 : pack_paths(stdin, true);
    char **cmd;
    if (run_ls) {
        cmd = argv;
        cmd[0] = "ls";
    } else if (paths) {
        if (!path_args(argc - 2, argv + 2)) {
            fputs("g --paths accepts filename filters, sort options and paths\n", stderr);
            return 2;
        }
        cmd = calloc((size_t)argc + 3, sizeof(*cmd));
        if (!cmd) return 2;
        cmd[0] = "rg";
        cmd[1] = "--files";
        cmd[2] = "--null";
        cmd[3] = "--color=never";
        memcpy(cmd + 4, argv + 2, ((size_t)argc - 1) * sizeof(*cmd));
    } else if (listing || blocks || line_mode || explicit_cmd) {
        if (argc <= first) return 2;
        cmd = argv + first;
    } else {
        line_mode = file_results(argc, argv);
        cmd = argv;
        cmd[0] = "rg";
    }
    /* Once the reader has gone, even one buffered group can hide EPIPE
     * until rg has already exited. Let rg see the original pipe directly. */
    if (paths || (!run_ls && cmd == argv)) {
        struct pollfd sink = {.fd = STDOUT_FILENO, .events = POLLOUT};
        if (poll(&sink, 1, 0) > 0 && (sink.revents & (POLLERR | POLLHUP))) {
            execvp(cmd[0], cmd);
            int code = errno == ENOENT ? 127 : 126;
            perror(cmd[0]);
            return code;
        }
    }
    int ends[2];
    if (pipe(ends)) return 2;
    pid_t child;
    int started = start_child(cmd, ends, &child);
    if (paths) free(cmd);
    close(ends[1]);
    if (started) { close(ends[0]); return started; }
    running_child = true;
    FILE *in = fdopen(ends[0], "r");
    int rc = 2;
    if (in) {
        if (explicit_cmd || signal(SIGPIPE, path_pipe_closed) != SIG_ERR) {
            if (listing) rc = pack_ls(in);
            else if (blocks) rc = pack_blocks(in);
            else rc = paths || line_mode ? pack_paths(in, line_mode) : pack(in);
        }
        fclose(in);
    } else {
        close(ends[0]);
        kill(child, SIGTERM);
    }
    int status;
    while (waitpid(child, &status, 0) < 0) if (errno != EINTR) return 2;
    if (rc || write_failed) return 2;
    return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}
