#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <signal.h>
#include <regex.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

#include "commands.h"
#include "commands.inc"

#define COUNT(a) (sizeof(a) / sizeof((a)[0]))
enum { DEFER = 256, RESUME_JOB_WATCH, SOURCE_READ, TEXT_LIMIT = 6000 };

/* Set capacity only when a read can usefully grow past the display limit. */
struct output {
    char bytes[TEXT_LIMIT + 1];
    size_t size;
    bool overflow;
    char *large;
    size_t capacity;
    bool json;
    bool pretty;
    bool verbatim;
    bool batched;
    bool no_retry;
    FILE *spool;
};

static const char *output_text(const struct output *out) {
    return out->large ? out->large : out->bytes;
}

static void release_output(struct output *out) {
    free(out->large);
    if (out->spool) fclose(out->spool);
}

#define OUTPUT_BUFFER(name) struct output name __attribute__((cleanup(release_output))) = {.capacity = 8192}

static char *output_space(struct output *out, size_t length) {
    if (out->overflow) return NULL;
    if (length < (out->large ? out->capacity : sizeof(out->bytes)) - out->size)
        return out->large ? out->large : out->bytes;
    if (!out->capacity || length >= 32 * 1024 * 1024 - out->size) {
        out->overflow = true;
        return NULL;
    }
    while (out->capacity < out->size + length + 1) out->capacity *= 2;
    bool first = !out->large;
    char *next = realloc(out->large, out->capacity);
    if (!next) {
        out->overflow = true;
        return NULL;
    }
    if (first) memcpy(next, out->bytes, out->size);
    out->large = next;
    return next;
}

static void append_bytes(struct output *out, const char *s, size_t length) {
    char *data = output_space(out, length);
    if (!data) return;
    memcpy(data + out->size, s, length);
    out->size += length;
    data[out->size] = 0;
}

static void append(struct output *out, const char *format, ...) {
    if (out->overflow) return;
    va_list args;
    va_start(args, format);
    char *data = out->large ? out->large : out->bytes;
    size_t left = (out->large ? out->capacity : sizeof(out->bytes)) - out->size;
    int n = vsnprintf(data + out->size, left, format, args);
    va_end(args);
    if (n < 0) {
        out->overflow = true;
        return;
    }
    if ((size_t)n >= left) {
        char *next = output_space(out, (size_t)n);
        if (!next) return;
        va_start(args, format);
        int written = vsnprintf(next + out->size, out->capacity - out->size, format, args);
        va_end(args);
        if (written != n) out->overflow = true;
    }
    out->size += (size_t)n;
}

/* Known-length ranges can check eight ASCII bytes at a time without
 * reading beyond the buffer. Non-ASCII input gets full UTF-8 validation. */
static bool ascii_bytes(const char *s, size_t length) {
    size_t i = 0;
    for (; i + 8 <= length; i += 8) {
        uint64_t word;
        memcpy(&word, s + i, sizeof(word));
        if (word & UINT64_C(0x8080808080808080)) return false;
    }
    for (; i < length; ++i)
        if ((unsigned char)s[i] >= 128) return false;
    return true;
}

static bool ascii(const char *s) {
    for (; *s; ++s)
        if ((unsigned char)*s >= 128) return false;
    return true;
}

/* Byte-preserving output is identical to the reference for well-formed UTF-8. */
static bool valid_utf8(const char *text) {
    const unsigned char *p = (const unsigned char *)text;
    while (*p) {
        unsigned c = *p++;
        if (c < 128) continue;
        unsigned len = c >= 0xf0 ? 3 : c >= 0xe0 ? 2 : 1;
        if (c < 0xc2 || c > 0xf4 || (c == 0xe0 && *p < 0xa0) || (c == 0xed && *p >= 0xa0) ||
            (c == 0xf0 && *p < 0x90) || (c == 0xf4 && *p >= 0x90))
            return false;
        while (len--)
            if ((*p++ & 0xc0) != 0x80) return false;
    }
    return true;
}

/* Compact JSON and bounded previews must agree even mid-escape. */
static size_t json_escape(char dst[6], unsigned char c) {
    static const char short_escape[32] = {
        ['\t'] = 't', ['\n'] = 'n', ['\r'] = 'r', ['\b'] = 'b', ['\f'] = 'f'
    };
    dst[0] = '\\';
    if (c >= 32 || short_escape[c]) {
        dst[1] = c >= 32 ? (char)c : short_escape[c];
        return 2;
    }
    memcpy(dst + 1, "u00", 3);
    dst[4] = (char)('0' + (c >> 4));
    dst[5] = "0123456789abcdef"[c & 15];
    return 6;
}

static void json_bytes(struct output *out, const char *s, bool lines) {
    while (*s && !out->overflow) {
        const char *start = s;
        while ((unsigned char)*s >= 32 && *s != '"' && *s != '\\') ++s;
        if (s > start) append_bytes(out, start, (size_t)(s - start));
        if (lines && *s == '\n') {
            ++s;
            if (*s && out->pretty) append_bytes(out, "\",\n    \"", 8);
            else append_bytes(out, "\",\"", *s ? 3 : 1);
        } else if (*s) {
            char escaped[6];
            size_t len = json_escape(escaped, (unsigned char)*s++);
            append_bytes(out, escaped, len);
        }
    }
}

static void write_json_body(struct output *out, const char *s) {
    json_bytes(out, s, false);
}

static void write_json_string(struct output *out, const char *s) {
    append_bytes(out, "\"", 1);
    write_json_body(out, s);
    append_bytes(out, "\"", 1);
}

static bool positive(const char *s, long *n) {
    if (!*s || strspn(s, "0123456789") != strlen(s)) return false;
    errno = 0;
    *n = strtol(s, NULL, 10);
    return !errno && *n > 0 && *n < LONG_MAX;
}

static bool positive_seconds(const char *value, double *seconds) {
    if (strspn(value, "+-0123456789.eE") != strlen(value)) return false;
    char *end;
    *seconds = strtod(value, &end);
    return !*end && *seconds > 0 && *seconds <= 31536000;
}

/* Accept argparse's -n5, -n 5, -n=5 and --limit=5 spellings. Return
 * an empty value for a missing operand so validation can defer it. */
static const char *numeric_option(int argc, char **argv, int *index, char flag, const char *name) {
    const char *arg = argv[*index];
    if (flag && arg[0] == '-' && arg[1] == flag) {
        if (arg[2]) return arg + 2 + (arg[2] == '=');
    } else {
        size_t n = strlen(name);
        if (strncmp(arg, name, n) || (arg[n] && arg[n] != '=')) return NULL;
        if (arg[n]) return arg + n + 1;
    }
    return *index + 1 == argc ? "" : argv[++*index];
}

static const struct entry *by_id(const char *s, bool *json) {
    long n;
    if (*s == '0' || !positive(s, &n) || n > 999) return NULL;
    if (n >= json_offset) {
        *json = true;
        n -= json_offset;
    }
    for (size_t i = 0; i < entries_count; ++i)
        if (entries[i].id == n) return &entries[i];
    return NULL;
}

static const struct entry *by_name(int argc, char **argv, int *used) {
    for (size_t i = 0; i < entries_count; ++i) {
        const char *s = entries[i].name;
        int j = 0;
        while (j < argc && *s) {
            size_t len = strcspn(s, " ");
            if (len != strlen(argv[j]) || strncmp(s, argv[j], len)) break;
            ++j;
            s += len;
            if (*s) ++s;
        }
        if (!*s) {
            *used = j;
            return &entries[i];
        }
    }
    return NULL;
}

static int lookup(int argc, char **argv, struct output *out) {
    struct output query = {0};
    for (int i = 0; i < argc; ++i) {
        if (!*argv[i] || strchr(argv[i], ' ') || (!i && argv[i][0] == '-')) return DEFER;
        append(&query, "%s%s", i ? " " : "", argv[i]);
    }
    if (query.overflow) return DEFER;
    for (size_t i = 0; i < entries_count; ++i)
        if (!strcmp(query.bytes, entries[i].name)) {
            append(out, "%d\n", entries[i].id);
            return 0;
        }
    for (size_t i = 0; i < entries_count; ++i) {
        const char *name = entries[i].name;
        if (!argc || (!strncmp(name, query.bytes, query.size) && name[query.size] == ' '))
            append(out, "%d %s\n", entries[i].id, name);
    }
    return out->size ? 0 : 1;
}

struct hit {
    const char *text;
    int id, rank;
};

static int priority(const void *ap, const void *bp) {
    const struct hit *a = ap, *b = bp;
    return a->rank == b->rank ? a->id - b->id : a->rank - b->rank;
}

static bool short_flag(const char *s) {
    return s[0] == '-' && isalpha((unsigned char)s[1]) && !s[2];
}

static size_t query_flags(char **words, size_t count, struct hit *hits) {
    const struct entry *selected = NULL;
    bool offset = false;
    if (count && strspn(words[0], "0123456789") == strlen(words[0])) {
        selected = by_id(*words++, &offset);
        if (!selected) return 0;
        --count;
    }
    bool aliases = selected && count;
    for (size_t j = 0; aliases && j < count; ++j) aliases = short_flag(words[j]);
    size_t n = 0;
    for (size_t i = 0; i < flag_rows_count; ++i) {
        int id = flag_rows[i].id;
        if (selected && id != selected->id) continue;
        const char *name = flag_text[flag_rows[i].index];
        const char *text = name + strlen(name) + 1;
        struct hit h = {text, id + (offset ? json_offset : 0), 0};
        if (aliases) {
            for (size_t j = 0; j < count; ++j) {
                if (!strncmp(text, words[j], 2) && strchr(", ", text[2])) {
                    hits[n++] = h;
                    break;
                }
            }
            continue;
        }
        if (selected && count == 1 && !strcasecmp(name, words[0])) {
            hits[0] = h;
            return 1;
        }
        size_t j = 0;
        while (j < count && strcasestr(text, words[j])) ++j;
        if (j == count) hits[n++] = h;
    }
    return n;
}

static int shell_frame(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (argc > 1 || (argc == 1 && strcmp(argv[0], "p"))) return DEFER;
    const char *guide = argc ? positional_frame_guide : frame_guide;
    if (json) {
        append(out, "{\"guide\":");
        write_json_string(out, guide);
        append(out, "}\n");
    } else {
        append(out, "%s\n", guide);
    }
    return 0;
}

/* In "8 git diff --stat" the final option belongs to the exact query. */
static bool tool_option(const struct output *terms, const char *arg) {
    if (terms->overflow || !terms->size) return false;
    size_t n = terms->size - 1;  /* skip the initial space */
    for (size_t i = 0; i < tool_names_count; ++i) {
        const char *s = tool_names[i].word;
        if (!strncasecmp(s, terms->bytes + 1, n) && s[n] == ' ' && !strcasecmp(s + n + 1, arg)) return true;
    }
    return false;
}

static int query(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    struct output terms = {0};
    bool options = false, flags = false, brief = false, terms_done = false;
    long limit = 8;
    int literal_end = 2;
    if (argc > 2 && (!strcmp(argv[0], "-f") || !strcmp(argv[0], "--flags")) &&
        strspn(argv[1], "0123456789") == strlen(argv[1])) {
        while (literal_end < argc && short_flag(argv[literal_end]) && strcmp(argv[literal_end], "-h")) {
            if (argv[literal_end][1] == 'n' && literal_end + 1 < argc) {
                const char *value = argv[literal_end + 1];
                if (!short_flag(value) && strncmp(value, "--", 2)) break;
            }
            ++literal_end;
        }
    }
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (*arg != '-' || (i >= 2 && i < literal_end) ||
            (i >= 2 && i + 1 == argc && !strcasecmp(argv[0], "git") && tool_option(&terms, arg))) {
            if (terms_done || !ascii(arg)) return DEFER;
            append(&terms, " %s", arg);
            continue;
        }
        if (terms.size) terms_done = true;
        if (!strcmp(arg, "--options")) options = true;
        else if (!strcmp(arg, "--flags")) flags = true;
        else if (!strcmp(arg, "--brief")) brief = true;
        else if (arg[1] == 'f' || arg[1] == 'o' || arg[1] == 'q') {
            if (arg[1] == 'q') brief = true;
            else if (arg[1] == 'f') flags = true;
            else options = true;
            if (!arg[2]) continue;
            if (arg[2] != 'n') return DEFER;
            const char *value = arg + 3;
            if (!*value && ++i < argc) value = argv[i];
            else if (*value == '=') ++value;
            if (!positive(value, &limit)) return DEFER;
        } else {
            const char *value = numeric_option(argc, argv, &i, 'n', "--limit");
            if (!value || !positive(value, &limit)) return DEFER;
        }
    }
    if (terms.overflow || options + flags + brief > 1) return DEFER;
    if (!flags) {
        for (char *s = terms.bytes; *s; ++s)
            *s = (char)tolower((unsigned char)*s);
    }
    struct output phrase = {0};
    char *words[32], *save = NULL;
    size_t count = 0;
    for (char *w = strtok_r(terms.bytes, " \r\n\t\v\f", &save); w;
         w = strtok_r(NULL, " \r\n\t\v\f", &save)) {
        if (count == COUNT(words)) return DEFER;
        append(&phrase, "%s%s", count ? " " : "", w);
        words[count++] = w;
    }
    if (!count && !flags) {
        if (json) {
            append(out, "{\"groups\":[");
            for (const char *s = groups; *s;) {
                size_t n = strcspn(s, " ");
                append(out, "%s\"%.*s\"", s == groups ? "" : ",", (int)n, s);
                s += n;
                if (*s) ++s;
            }
            append(out, "]}\n");
        } else
            append(out, "%s\n", groups);
        return 0;
    }
    bool numeric = true;
    for (size_t i = 0; i < count; ++i)
        if (strspn(words[i], "0123456789") != strlen(words[i])) numeric = false;
    /* The generated table bounds are fixed at link time. Numeric lookups can
     * repeat an ID, so those need one slot per word. */
    struct hit hits[flags ? flag_rows_count : numeric ? count : entries_count];
    size_t n = 0;
    if (flags) n = query_flags(words, count, hits);
    else if (numeric) {
        for (size_t i = 0; i < count; ++i) {
            bool offset = false;
            const struct entry *e = by_id(words[i], &offset);
            if (!e && count > 1) return DEFER;
            if (e) {
                /* The batch JSON alias excludes both text framing modes. */
                unsigned usage = brief || (offset && e->id == 55) ? e->brief : e->full;
                hits[n++] = (struct hit){e->name + usage, e->id + (offset ? json_offset : 0), 0};
            }
        }
    } else {
        bool selected[entries_count];
        memset(selected, 0, sizeof(selected));
        bool by_tool = false;
        for (size_t i = 0; i < tool_names_count; ++i) {
            if (strcmp(phrase.bytes, tool_names[i].word)) continue;
            selected[tool_names[i].index] = true;
            by_tool = true;
        }
        for (size_t i = 0; i < entries_count; ++i) {
            if (by_tool && !selected[i]) continue;
            const struct entry *e = &entries[i];
            bool found = true, name_match = true;
            for (size_t j = 0; j < count; ++j) {
                if (!by_tool && !strstr(e->name + e->search, words[j])) {
                    found = false;
                    break;
                }
                if (!strstr(e->name, words[j])) name_match = false;
            }
            if (found) hits[n++] = (struct hit){e->name + (options ? e->full : e->brief), e->id,
                                                !strcmp(phrase.bytes, e->name) ? 0 : name_match ? 1 : 2};
        }
        qsort(hits, n, sizeof(*hits), priority);
    }
    size_t show = n < (size_t)limit ? n : (size_t)limit;
    if (json) append(out, "{\"signatures\":[");
    for (size_t j = 0; j < show; ++j) {
        struct output line = {0};
        append(&line, "%d %s", hits[j].id, hits[j].text);
        if (line.overflow) return DEFER;
        if (json) {
            if (j) append(out, ",");
            write_json_string(out, line.bytes);
        } else
            append(out, "%s\n", line.bytes);
    }
    if (json)
        append(out, "],\"more\":%zu}\n", n - show);
    else if (show < n)
        append(out, "+%zu\n", n - show);
    return n ? 0 : 1;
}

/* Select gzip before applying line or record offsets. */
static bool gzip_path(const char *path) {
    const char *dot = strrchr(path, '.');
    return dot && !strcasecmp(dot, ".gz");
}

static bool simple_path(const char *s) {
    size_t n = strlen(s);
    return n && valid_utf8(s) && *s != '-' && *s != '~' && strcmp(s, ".") &&
           (n == 1 || s[n - 1] != '/') && strncmp(s, "./", 2) && !strstr(s, "//") &&
           !strstr(s, "/./") && !(n >= 2 && !strcmp(s + n - 2, "/."));
}

static void json_path(struct output *out, const char *path) {
    if (*path == '/') {
        write_json_string(out, path);
        return;
    }
    char *cwd = getcwd(NULL, 0);
    if (!cwd || !valid_utf8(cwd)) {
        free(cwd);
        out->overflow = true;
        return;
    }
    struct output full = {0};
    append(&full, "%s%s%s", cwd, strcmp(cwd, "/") ? "/" : "", path);
    if (full.overflow)
        out->overflow = true;
    else
        write_json_string(out, full.bytes);
    free(cwd);
}

static int file_stat(int id, int argc, char **argv, bool json, struct output *out) {
    if (argc != 1 || !simple_path(argv[0])) return DEFER;
    struct stat st;
    if (lstat(argv[0], &st)) return DEFER;
    if (id == 123) {
        if (json)
            append(out, "{\"mode\":\"%o\",\"file\":", (unsigned)(st.st_mode & 07777));
        else
            append(out, "%o\n", (unsigned)(st.st_mode & 07777));
    } else {
        if (json)
            append(out, "{\"size\":%jd,\"file\":", (intmax_t)st.st_size);
        else
            append(out, "%jd\n", (intmax_t)st.st_size);
    }
    if (json) {
        json_path(out, argv[0]);
        append(out, "}\n");
    }
    return 0;
}

struct range {
    long first, last;
};
static int range_order(const void *ap, const void *bp) {
    const struct range *a = ap, *b = bp;
    if (a->first != b->first) return a->first > b->first ? 1 : -1;
    return (a->last > b->last) - (a->last < b->last);
}

static size_t merge_ranges(struct range *ranges, size_t nr) {
    qsort(ranges, nr, sizeof(*ranges), range_order);
    size_t merged = 0;
    for (size_t i = 0; i < nr; ++i) {
        if (merged && ranges[i].first - 1 <= ranges[merged - 1].last) {
            if (ranges[i].last > ranges[merged - 1].last) ranges[merged - 1].last = ranges[i].last;
        } else
            ranges[merged++] = ranges[i];
    }
    return merged;
}

static bool parse_range(const char *s, struct range *r) {
    const char *dash = strchr(s, '-');
    if (!dash) {
        if (!positive(s, &r->first)) return false;
        r->last = r->first;
        return true;
    }
    char first[32];
    size_t n = (size_t)(dash - s);
    if (n >= sizeof(first)) return false;
    memcpy(first, s, n);
    first[n] = '\0';
    if (!positive(first, &r->first)) return false;
    if (!dash[1]) {
        r->last = LONG_MAX;
        return true;
    }
    return positive(dash + 1, &r->last) && r->first <= r->last;
}

static void emit_run(struct output *out, long a, long b, const char *line, bool json, bool first) {
    if (json) {
        append(out, "%s[%ld,%ld,", first ? "" : ",", a, b);
        write_json_string(out, line);
        append(out, "]");
    } else if (a == b)
        append(out, "%ld\t%s\n", a, line);
    else
        append(out, "%ld-%ld\t%s\n", a, b, line);
}

static int regular_fd(const char *path, struct stat *st) {
    if (stat(path, st) || !S_ISREG(st->st_mode)) return -1;
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return -1;
    if (fstat(fd, st) || !S_ISREG(st->st_mode)) {
        close(fd);
        return -1;
    }
    return fd;
}

static FILE *open_regular(const char *path) {
    struct stat st;
    int fd = regular_fd(path, &st);
    if (fd < 0) return NULL;
    FILE *f = fdopen(fd, "rb");
    if (!f) close(fd);
    return f;
}

#if defined(COPS_MD4C) || defined(COPS_JANSSON) || defined(COPS_CRYPTO)
/* Small, finite inputs for readers that need a mutable copy. Reject partial
 * reads and embedded NULs before any output is rendered. */
static char *small_text(const char *path, size_t limit) {
    struct stat st;
    int fd = regular_fd(path, &st);
    if (fd < 0) return NULL;
    char *data = NULL;
    if (st.st_size >= 0 && (uintmax_t)st.st_size <= limit) {
        size_t size = (size_t)st.st_size;
        data = malloc(size + 1);
        /* Ask for one more byte to catch growing or virtual files. A short
         * read goes to the compatibility handler before emitting anything. */
        if (data && read(fd, data, size + 1) == st.st_size && !memchr(data, 0, size)) {
            data[size] = 0;
        } else {
            free(data);
            data = NULL;
        }
    }
    close(fd);
    return data;
}
#endif

#include "lines.inc"
#include "capture.inc"
#include "gzip.inc"
#include "render.inc"
#include "edges.inc"
#ifdef COPS_ZLIB
#include "verify.inc"
#endif
#include "save.inc"

/* A trailing LF ends the last physical line. For a bare result we need
 * only enough prefix lines to establish a gap after earlier ranges.
 * Numbered results pass LONG_MAX for an exact first line. */
static bool tail_position(int fd, long lines, long through, off_t *start, struct range *span) {
    char block[65536];
    struct stat st;
    if (fstat(fd, &st) || st.st_size < 0 || st.st_size >= LONG_MAX) return false;
    off_t end = st.st_size;
    *start = 0;
    *span = (struct range){1, 0};
    if (!end) return pread(fd, block, 1, 0) == 0;
    long want = lines;
    size_t chunk = want < 256 ? 8192 : sizeof(block);
    while (end) {
        size_t n = end < (off_t)chunk ? (size_t)end : chunk;
        if (pread(fd, block, n, end - n) != (ssize_t)n) return false;
        if (end == st.st_size && block[n - 1] != '\n') --want;
        end -= n;
        long count = block_newlines(block, n);
        if (count > want) {
            uint64_t found;
            *start = end + line_span(block, n, count - want, &found);
            span->first += (long)found;
            want = 0;
            break;
        }
        want -= count;
        chunk = sizeof(block);
    }
    for (off_t pos = 0; pos < end && span->first <= through; ) {
        size_t n = end - pos < (off_t)sizeof(block) ? (size_t)(end - pos) : sizeof(block);
        if (pread(fd, block, n, pos) != (ssize_t)n) return false;
        span->first += block_newlines(block, n);
        pos += n;
    }
    span->last = span->first - 1 + (lines - want);
    return true;
}

/* Skip unrequested bytes without allocating a line-sized buffer. Retain the
 * exact line count for out-of-bounds lookups, including a final partial line. */
static bool skip_lines(FILE *stream, long *current, long through) {
    char block[65536], last = '\n';
    size_t size = through - *current < 256 ? 4096 : sizeof(block);
    while (*current < through) {
        size_t n = fread(block, 1, size, stream);
        if (!n) {
            if (last != '\n') ++*current;
            return !ferror(stream);
        }
        uint64_t count;
        size_t used = line_span(block, n, (uint64_t)(through - *current), &count);
        *current += (long)count;
        if (used < n) return !fseeko(stream, -(off_t)(n - used), SEEK_CUR);
        last = block[n - 1];
        size = sizeof(block);
    }
    return true;
}

static void append_number(struct output *out, long number) {
    char digits[3 * sizeof(long) + 1];
    char *p = digits + sizeof(digits);
    *--p = '\t';
    do {
        *--p = (char)('0' + number % 10);
        number /= 10;
    } while (number);
    append_bytes(out, p, (size_t)(digits + sizeof(digits) - p));
}

#include "json_spool.inc"

#ifdef COPS_AVX2
/* Find quotes, backslashes and ASCII controls in parallel. Only the selected
 * bytes need escaping. This input is a validated block of at most 65539 bytes. */
__attribute__((target("avx2")))
static void json_line_vectors(struct output *out, const char *s, size_t len) {
    char *data = output_space(out, (out->pretty ? 8 : 6) * len);
    if (!data) return;
    char *dst = data + out->size;
    size_t plain = 0, i = 0;
    const __m256i limit = _mm256_set1_epi8(31);
    for (; i + 32 <= len; i += 32) {
        __m256i b = _mm256_loadu_si256((const __m256i *)(s + i));
        __m256i ctrl = _mm256_cmpeq_epi8(_mm256_max_epu8(b, limit), limit);
        __m256i quote = _mm256_cmpeq_epi8(b, _mm256_set1_epi8('"'));
        __m256i slash = _mm256_cmpeq_epi8(b, _mm256_set1_epi8('\\'));
        unsigned mask = (unsigned)_mm256_movemask_epi8(_mm256_or_si256(ctrl, _mm256_or_si256(quote, slash)));
        while (mask) {
            size_t at = i + (size_t)__builtin_ctz(mask);
            mask &= mask - 1;
            memcpy(dst, s + plain, at - plain);
            dst += at - plain;
            plain = at + 1;
            if (s[at] == '\n') {
                *dst++ = '"';
                if (plain < len) {
                    *dst++ = ',';
                    if (out->pretty) {
                        memcpy(dst, "\n    ", 5);
                        dst += 5;
                    }
                    *dst++ = '"';
                }
            } else dst += json_escape(dst, (unsigned char)s[at]);
        }
    }
    memcpy(dst, s + plain, i - plain);
    out->size = (size_t)(dst - data) + i - plain;
    data[out->size] = 0;
    json_bytes(out, s + i, true);
}
#endif

static void range_json_block(struct output *out, const char *block, size_t len, bool lf, bool first) {
    if (lf) {
        if (out->pretty) append_bytes(out, first ? "\n    \"" : ",\n    \"", first ? 6 : 7);
        else append_bytes(out, first ? "\"" : ",\"", first ? 1 : 2);
    }
#ifdef COPS_AVX2
    if (len >= 256 && __builtin_cpu_supports("avx2")) json_line_vectors(out, block, len);
    else
#else
    (void)len;
#endif
    json_bytes(out, block, true);
}

/* Sequential reads work for regular files and Git pipes. A line spanning
 * several blocks gets one prefix or one pair of JSON quotes. A nonzero
 * number gives the label of the first returned line. */
static bool read_range(FILE *stream, struct range range, long number,
                       struct output *out, struct render_file *rendered, bool *complete,
                       struct local_save *save) {
    uint64_t skip = (uint64_t)(range.first - 1);
    uint64_t left = (uint64_t)(range.last - range.first) + 1;
    char bytes[65536 + 4];
    /* Most early windows need only a few pages. Grow quickly for long lines. */
    size_t size = range.last <= 1024 ? 4096 : 65536;
    bool lf = true, first = true;
    while (left) {
        size_t n = fread(bytes, 1, size, stream);
        if (!n) break;
        if (size < 65536) size *= 2;
        char *block = bytes;
        uint64_t lines;
        if (skip) {
            size_t offset = line_span(bytes, n, skip, &lines);
            skip -= lines;
            if (offset == n) continue;
            block += offset;
            n -= offset;
        }
        size_t len = line_span(block, n, left, &lines);
        left -= lines;
        if (memchr(block, 0, len)) return false;
        block[len] = 0;
        if (!ascii_bytes(block, len) && !valid_utf8(block)) {
            /* A block boundary can cut through the final codepoint. */
            if (!left || (unsigned char)block[len - 1] < 128) return false;
            unsigned extra = 0;
            do {
                int c = fgetc(stream);
                if (++extra > 3 || (c & 0xc0) != 0x80) return false;
                block[len++] = (char)c;
                block[len] = 0;
            } while (!valid_utf8(block));
        }
        if (save) {
            range_json_block(&save->buffer, block, len, lf, first);
            if (!save_flush(save)) return false;
        }
        if (out->json) {
            range_json_block(out, block, len, lf, first);
            lf = block[len - 1] == '\n';
            if (!spool_json(out)) return false;
        } else if (number) {
            for (char *p = block; p < block + len; ) {
                char *next = memchr(p, '\n', (size_t)(block + len - p));
                if (lf) append_number(out, number++);
                append_bytes(out, p, (size_t)((next ? next + 1 : block + len) - p));
                lf = next != NULL;
                p = next ? next + 1 : block + len;
            }
        } else {
            lf = block[len - 1] == '\n';
            append_bytes(out, block, len);
        }
        first = false;
        /* A batch can still defer. Don't create a recovery file for a discarded read. */
        if (out->batched && out->size > TEXT_LIMIT) return false;
        if (out->overflow || (!out->json && out->size >= 65536 && !render_flush(rendered, out))) return false;
    }
    if (save) {
        if (!lf) append(&save->buffer, "\"");
        append(&save->buffer, first ? "]\n}\n" : "\n  ]\n}\n");
    }
    if (!lf) append(out, out->json ? "\"" : "\n");
    if (complete) *complete = !left;
    return !ferror(stream) && !out->overflow && (!out->spool || !fseeko(out->spool, 0, SEEK_SET));
}

static bool finish_range(struct render_file *rendered, struct output *out, bool ok) {
    if (rendered->fd < 0) return ok;
    return render_close(rendered, out, ok && !out->overflow && render_flush(rendered, out));
}

static int file_lines(int id, int argc, char **argv, bool json, struct output *out) {
    bool fold = id == 24, numbered = false, compressed = false;
    long limit = 40, tail = 0;
    const char *path = NULL, *dest = fold ? NULL : save_tail(&argc, argv, &compressed);
    struct range ranges[64];
    size_t nr = 0;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        const char *value = fold ? numeric_option(argc, argv, &i, 'n', "--limit")
                                 : numeric_option(argc, argv, &i, 't', "--tail");
        if (!fold && !strncmp(arg, "-nt", 3)) {
            numbered = true;
            value = arg[3] ? arg + 3 : i + 1 < argc ? argv[++i] : "";
        }
        if (value) {
            if (!positive(value, fold ? &limit : &tail)) return DEFER;
        } else if (!fold && (!strcmp(arg, "-n") || !strcmp(arg, "--number"))) {
            if (dest && path && i != argc - 1) return DEFER;
            numbered = true;
        } else if (*arg == '-')
            return DEFER;
        else if (!path)
            path = arg;
        else if (nr == COUNT(ranges) || !parse_range(arg, &ranges[nr]))
            return DEFER;
        else {
            if (!fold && strchr(arg, '-')) return DEFER;
            ++nr;
        }
    }
    if (!path || !simple_path(path) || (tail && nr) || (dest && out->batched)) return DEFER;
    /* Save alias checks need the descriptor of the original input. */
    if (dest && gzip_path(path)) return DEFER;
    if (!fold) {
        if (nr > 2 || (nr == 2 && ranges[1].first < ranges[0].first)) return DEFER;
        if (nr == 2) {
            ranges[0].last = ranges[1].first;
            nr = 1;
        }
    }
    if (!nr) ranges[nr++] = (struct range){1, LONG_MAX};
    nr = merge_ranges(ranges, nr);
    FILE *stream = open_log_input(path);
    if (!stream) return DEFER;
    long label = ranges[0].first;
    if (tail) {
        off_t start;
        struct range suffix;
        long through = numbered || json || dest ? LONG_MAX : 0;
        if (!tail_position(fileno(stream), tail, through, &start, &suffix) ||
            fseeko(stream, start, SEEK_SET)) {
            fclose(stream);
            return DEFER;
        }
        label = suffix.first;
        ranges[0].last = tail;
    }
    LOCAL_SAVE(saved, dest, compressed);
    if (dest) {
        if (!save_begin(saved, dest, fileno(stream))) {
            fclose(stream);
            return DEFER;
        }
        append(&saved->buffer, "{\n  \"file\": ");
        json_path(&saved->buffer, path);
        append(&saved->buffer, ",\n  \"first\": %ld,\n  \"lines\": [", label);
    }
    out->capacity = 8192;
    out->json = json;
    if (json) {
        append(out, "{\"file\":");
        json_path(out, path);
        if (fold)
            append(out, ",\"runs\":[");
        else
            append(out, ",\"first\":%ld,\"lines\":[", label);
    }
    char *line = NULL, *previous = NULL;
    size_t capacity = 0, at = 0;
    long n = 0, first = 0, last = 0, runs = 0, resume = 0;
    bool old_lf = false;
    ssize_t size;
    int status = 0;
    struct render_file rendered = {.fd = -1};
    if (!fold && !read_range(stream, ranges[0], numbered ? label : 0, out, &rendered, NULL, saved))
        status = DEFER;
    while (fold && n < ranges[nr - 1].last && !out->overflow) {
        if (n == ranges[at].last) ++at;
        if (n < ranges[at].first - 1 && !skip_lines(stream, &n, ranges[at].first - 1)) {
            status = DEFER;
            break;
        }
        size = getline(&line, &capacity, stream);
        if (size < 0) break;
        ++n;
        bool lf = size && line[size - 1] == '\n';
        if (lf) line[--size] = '\0';
        if ((size_t)size != strlen(line) || !valid_utf8(line)) {
            status = DEFER;
            break;
        }
        if (previous && n == last + 1 && lf == old_lf && !strcmp(previous, line)) {
            last = n;
        } else {
            if (previous) emit_run(out, first, last, previous, json, runs == 1);
            free(previous);
            previous = NULL;
            if (runs == limit) {
                resume = n;
                break;
            }
            if ((size_t)size > TEXT_LIMIT || !(previous = strdup(line))) {
                status = DEFER;
                break;
            }
            first = last = n;
            old_lf = lf;
            ++runs;
        }
    }
    if (ferror(stream)) status = DEFER;
    if (previous) emit_run(out, first, last, previous, json, runs == 1);
    free(previous);
    free(line);
    fclose(stream);
    if (dest && !status) {
        if (json) {
            append(out, "],\"saved_to\":");
            write_json_string(out, saved->path);
            append(out, "}\n");
        } else {
            append(out, "%sSaved: %s\n", out->size ? "" : "\n", saved->path);
        }
        if (out->overflow || !save_commit(saved)) status = DEFER;
    }
    if (!finish_range(&rendered, out, status == 0)) return DEFER;
    if (dest) return status;
    if (json) {
        append(out, "]");
        if (fold) {
            if (resume)
                append(out, ",\"next\":%ld", resume);
            else
                append(out, ",\"next\":null");
        }
        append(out, "}\n");
    } else if (resume)
        append(out, "+%ld\n", resume);
    return status;
}

#include "plugin.inc"
#include "files.inc"
#include "json.inc"
#include "jobs.inc"
#include "trace.inc"
#include "json_rows.inc"
#include "mail_config.inc"
#include "fs_scan.inc"
#ifdef COPS_MAIL
#include "mail_loader.inc"
#include "mail.inc"
#include "mail_next.inc"
#include "mail_events.inc"
#endif
#include "git.inc"
#include "text.inc"
#include "search_reads.inc"
#include "hits.inc"
#include "symbols.inc"
static int64_t repo_deadline_ms;
#include "git_reads.inc"
#include "repo_check.inc"
#include "review.inc"
#include "lookup.inc"
#include "windows.inc"
#include "sections.inc"
#include "passages.inc"
#include "issues.inc"
#include "process_reads.inc"
#include "service_reads.inc"
#include "pytest.inc"

typedef int (*handler)(int, int, char **, bool, struct output *);
static handler implementation(int id);
#include "batch.inc"

static handler implementation(int id) {
#ifdef COPS_JANSSON
    if (id == 68 || ((unsigned)id < COUNT(gh_views) && gh_views[id].domain)) return view_read;
    if (id == 76 || id == 78 || id == 79 || id == 150 || id == 151) return issue_comments;
    if (id == 61 || id == 62) return gh_contents;
    if (id == 12 || id == 60 || id == 93) return gh_paths;
    if (id == 16 || id == 66 || id == 77 || id == 94 || id == 96 || id == 97) return gh_list;
    if (id == 17 || id == 63 || id == 64 || id == 65) return gh_scalar;
    if (id == 67) return gh_rate;
    if (id == 14 || id == 15 || id == 82 || id == 84 || id == 95) return gh_actions;
    if (id == 85 || id == 86) return run_inspect;
    if (id >= 144 && id <= 146) return service_query;
#endif
    switch (id) {
    case 4:
        return passage_search;
#ifdef COPS_MD4C
    case 113:
        return markdown_sections;
#endif
#ifdef COPS_MAIL
    case 170:
    case 171:
    case 172:
    case 173:
    case 174:
    case 175:
    case 176:
    case 177:
        return mail_command;
    case 178:
        return mail_next;
    case 179:
        return mail_events;
#endif
#ifdef COPS_JANSSON
    case 1:
    case 2:
    case 154:
        return job_read;
    case 3:
        return json_get;
    case 115:
    case 116:
    case 117:
        return table_read;
    case 10:
        return search_read;
    case 114:
        return source_windows;
    case 110:
    case 111:
    case 112:
        return text_search;
#endif
#ifdef COPS_CRYPTO
    case 122:
        return file_hash;
#endif
    case 8:
        return query;
    case 7:
        return disk_read;
    case 9:
        return shell_frame;
    case 26:
        return pytest_run;
#ifdef COPS_ZLIB
    case 53:
        return verify_run;
#endif
    case 21:
        return search_read;
    case 54:
        return hits_read;
    case 55:
        return batch_read;
    case 11:
    case 24:
        return file_lines;
    case 18:
    case 19:
        return source_lookup;
    case 20:
    case 25:
        return traceback;
    case 30:
        return git_blob_lines;
    case 31:
    case 42:
        return git_commits;
    case 13:
    case 32:
    case 39:
    case 40:
    case 43:
    case 46:
        return git_path_list;
    case 41:
        return git_divergence;
    case 44:
        return git_branch_refs;
    case 45:
        return git_tracked_count;
    case 48:
        return git_contains;
#ifdef COPS_JANSSON
    case 49:
        return repo_inspect;
    case 51:
        return repo_review;
#endif
    case 50:
    case 153:
        return repo_check;
    case 33:
    case 34:
    case 35:
    case 36:
    case 37:
    case 38:
        return git_scalar;
    case 119:
        return peek;
    case 120:
    case 121:
        return fs_scan;
    case 125:
        return file_line_counts;
    case 126:
        return file_info;
    case 123:
    case 124:
        return file_stat;
    case 130:
    case 131:
        return process_link;
    case 132:
    case 133:
        return process_read;
    case 140:
    case 141:
    case 142:
    case 143:
        return service_read;
    default:
        return NULL;
    }
}

static bool plain_help(void) {
    const char *width = getenv("COLUMNS"), *colors = getenv("PYTHON_COLORS");
    return !isatty(STDOUT_FILENO) && !isatty(STDERR_FILENO) && (!width || !strcmp(width, "80")) &&
           (!colors || !strcmp(colors, "0")) && !getenv("FORCE_COLOR");
}

static bool help_flag(const char *s) {
    return !strcmp(s, "-h") || !strcmp(s, "--help");
}

static int dispatch(const char *name, int argc, char **argv, struct output *out) {
    bool json = false;
    const struct entry *entry = by_id(name, &json);
    bool direct = entry != NULL;
    if (!entry) {
        if (!strcmp(name, "cops") && argc == 1 && !strcmp(argv[0], "-hh") && plain_help()) {
            append(out, "%s", full_help);
            return 0;
        }
        if (!strcmp(name, "cops") && argc == 2 && help_flag(argv[1]) && plain_help()) {
            for (size_t i = 0; i < menus_count; ++i)
                if (!strcmp(argv[0], menus[i].name)) {
                    append(out, "%s", menus[i].help);
                    return 0;
                }
        }
        if (isdigit((unsigned char)*name)) return DEFER;
        if (argc == 1 && (!strcmp(argv[0], "-h") || !strcmp(argv[0], "--help"))) {
            append(out, "%s\n", root_help);
            return 0;
        }
        if (!argc) {
            append(out, "%s\n", groups);
            return 0;
        }
        if (!strcmp(argv[0], "id")) return lookup(argc - 1, argv + 1, out);
        if (argc == 1)
            for (size_t i = 0; i < menus_count; ++i)
                if (!strcmp(argv[0], menus[i].name)) {
                    append(out, "%s\n", menus[i].children);
                    return 0;
                }
        if (!strcmp(argv[0], "--json")) {
            json = true;
            --argc;
            ++argv;
        }
        if (!argc || (json && isdigit((unsigned char)argv[0][0]))) return DEFER;
        int used = 1;
        entry = by_id(argv[0], &json);
        if (!entry) entry = by_name(argc, argv, &used);
        if (!entry) return DEFER;
        argc -= used;
        argv += used;
    }
    if (entry->id != 26 && argc == 1 && help_flag(argv[0]) &&
        (direct || !strcmp(name, "cops")) && plain_help()) {
        /* Generated layout: common body, then named, numeric and JSON usages. */
        const char *help = entry->name + entry->help;
        const char *usage = help + strlen(help) + 1;
        if (direct && entry->id != 27) {
            usage += strlen(usage) + 1;
            if (json) usage += strlen(usage) + 1;
        }
        append(out, "%s%s", usage, help);
        return 0;
    }
    bool separator = false;
    for (int i = 0; i < argc; ++i)
        if (!strcmp(argv[i], "--")) separator = true;
    if (entry->id != 26 && entry->id != 53 && entry->id != 55 &&
        !separator && argc && !strcmp(argv[argc - 1], "--json")) {
        json = true;
        --argc;
    }
    if (entry->id >= 27 && entry->id <= 29) {
#ifdef COPS_CRYPTO
        return cached_symbols(entry->id, argc, argv, json, out);
#endif
        return SOURCE_READ;
    }
    handler fn = implementation(entry->id);
    return fn ? fn(entry->id, argc, argv, json, out) : DEFER;
}

static int backend(char **argv, const char *job_resume, bool source) {
    unsetenv("_COPS_NATIVE_SOURCE_FD");
    if (source_candidates_fd >= 0) {
        char number[32];
        snprintf(number, sizeof(number), "%d", source_candidates_fd);
        if (!fcntl(source_candidates_fd, F_SETFD, 0)) setenv("_COPS_NATIVE_SOURCE_FD", number, 1);
    }
    char deadline[32];
    snprintf(deadline, sizeof(deadline), "%" PRId64, repo_deadline_ms);
    if (repo_deadline_ms ? setenv("_COPS_NATIVE_REPO_DEADLINE_MS", deadline, 1)
                         : unsetenv("_COPS_NATIVE_REPO_DEADLINE_MS")) {
        perror("cops");
        return 2;
    }
    char *script = python_entry(source);
    if (!script || setenv("_COPS_NATIVE_ARGV0", argv[0], 1) ||
        (job_resume ? setenv("_COPS_NATIVE_JOB_RESUME", job_resume, 1) : unsetenv("_COPS_NATIVE_JOB_RESUME"))) {
        perror("cops");
        free(script);
        return 2;
    }
    execv(script, argv);
    perror(script);
    free(script);
    return 2;
}

int main(int argc, char **argv) {
    const char *slash = strrchr(argv[0], '/');
    if (argc > 1 && !strcmp(argv[1], "--mail-call") &&
        !isdigit((unsigned char)(slash ? slash[1] : argv[0][0]))) {
#ifdef COPS_MAIL
        long id;
        if (argc < 4 || !positive(argv[2], &id) || id < 170 || id > 179 ||
            (strcmp(argv[3], "json") && strcmp(argv[3], "text"))) return 2;
        struct output out = {0};
        handler fn = implementation((int)id);
        int code = fn ? fn((int)id, argc - 4, argv + 4, !strcmp(argv[3], "json"), &out) : DEFER;
        if (code == DEFER || out.overflow) {
            fputs("cops: invalid mail arguments\n", stderr);
            return 2;
        }
        if (out.size && fwrite(out.bytes, 1, out.size, stdout) != out.size) return 2;
        return code;
#else
        fputs("cops: build mail with make, libcurl and Jansson\n", stderr);
        return 2;
#endif
    }
    if (argc == 2 && !strcmp(argv[1], "--native-ids") &&
        !isdigit((unsigned char)(slash ? slash[1] : argv[0][0]))) {
        for (size_t i = 0; i < entries_count; ++i)
            if (implementation(entries[i].id)) printf("%d\n", entries[i].id);
        return 0;
    }
    struct output out = {0};
    int code = dispatch(slash ? slash + 1 : argv[0], argc - 1, argv + 1, &out);
    if (code == RESUME_JOB_WATCH) return backend(argv, out.bytes, false);
    if (code == SOURCE_READ) return backend(argv, NULL, true);
    if (code == DEFER || out.overflow || (out.large && !out.json && !out.batched && !render_preview(&out))) {
        release_output(&out);
        if (out.no_retry) {
            fputs("cops: cannot render check result\n", stderr);
            return 2;
        }
        return backend(argv, NULL, false);
    }
    signal(SIGPIPE, SIG_IGN);
    if (!publish_output(&out)) code = errno == EPIPE ? 0 : 2;
    release_output(&out);
    return code;
}
