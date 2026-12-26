/* Session-local references for line ranges previously delivered on stdout. */
#define _XOPEN_SOURCE 700
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/uio.h>
#include <unistd.h>
#include "lines.inc"

#define SOURCE_LIMIT (1024 * 1024)
#define HISTORY_LIMIT (8 * SOURCE_LIMIT)
#define RECORD_LIMIT 512
#define LINE_LIMIT 65536

struct header {
    uint64_t device, inode;
    uint32_t magic, first, count, path_size, data_size;
};
#define RECORD_MAGIC UINT32_C(0x43535231)
#define INDEXED_MAGIC UINT32_C(0x43535232)
#define MIN_REFERENCE_BYTES 48
#define SHIFT_BUDGET (2 * SOURCE_LIMIT)

struct record {
    struct header h;
    const char *path, *data;
    const unsigned char *unique;
    unsigned cursor_line;
    size_t cursor;
};

struct history {
    int fd;
    char *map;
    size_t bytes, count;
    struct record records[RECORD_LIMIT];
};

static bool number(const char **ptr, uint64_t *result) {
    const char *p = *ptr;
    if (*p < '0' || *p > '9') return false;
    uint64_t n = 0;
    while (*p >= '0' && *p <= '9') {
        unsigned digit = (unsigned)(*p++ - '0');
        if (n > (UINT64_MAX - digit) / 10) return false;
        n = n * 10 + digit;
    }
    *ptr = p;
    *result = n;
    return n != 0;
}

/* A batched stream normally needs no framing. Track offsets only in reference
   mode so even a literal handle or a missing final LF remains unambiguous. */
static bool track_batch;
static uint64_t written, line_start;

static bool output(const void *data, size_t n) {
    if (fwrite(data, 1, n, stdout) != n) return false;
    if (track_batch && n) {
        const char *bytes = data;
        for (size_t i = n; i > 0; --i) {
            if (bytes[i - 1] == '\n') { line_start = written + i; break; }
        }
        written += n;
    }
    return true;
}

static void raw_span(uint64_t start, uint64_t end) {
    static uint64_t labelled;
    if (track_batch && end > start && end > labelled) {
        fprintf(stderr, "cops-read: raw bytes [%" PRIu64 ",%" PRIu64 ")\n", start, end);
        labelled = end;
    }
}

static bool handle(const char *p, uint64_t *id, uint64_t *first, uint64_t *last) {
    if (*p++ != '@' || !number(&p, id)) return false;
    *first = *last = 0;
    if (!*p) return true;
    return *p++ == ':' && number(&p, first) && *p++ == '-' && number(&p, last) &&
           !*p && *first <= *last;
}

/* Retain just a possible handle across reads, never a whole source line. */
struct literal_scan {
    char token[80];
    size_t used;
    bool midline, found;
};

static const char literal_warning[] = "cops-read: literal handles; raw stdout\n";

static bool literal_line(struct literal_scan *s) {
    size_t len = s->used;
    if (!len) return false;
    if (s->token[len - 1] == '\r') --len;
    if (len == sizeof(s->token) || memchr(s->token, 0, len)) return false;
    s->token[len] = 0;
    uint64_t id, first, last;
    return handle(s->token, &id, &first, &last);
}

static void literal_handles(struct literal_scan *s, const char *data, size_t n) {
    const char *p = data, *end = data + n;
    while (p < end && !s->found) {
        if (!s->used) {
            p = memchr(p, '@', (size_t)(end - p));
            if (!p) break;
            if (p == data ? s->midline : p[-1] != '\n') { ++p; continue; }
        }
        const char *nl = memchr(p, '\n', (size_t)(end - p));
        const char *stop = nl ? nl : end;
        /* number() accepts arbitrarily many leading zeros but rejects zero. */
        while (p < stop && s->used < sizeof(s->token)) {
            if (*p != '0' || !s->used || !strchr("@:-", s->token[s->used - 1]))
                s->token[s->used++] = *p;
            ++p;
        }
        if (p == stop) {
            if (!nl) break;
            s->found = literal_line(s);
        }
        s->used = 0;
        if (!nl) break;
        p = nl + 1;
    }
    if (n) s->midline = end[-1] != '\n';
}

static bool raw_output(struct literal_scan *scan, const char *data, size_t n) {
    if (scan) literal_handles(scan, data, n);
    return output(data, n);
}

/* Also handles pipes and files too large for the history, with bounded memory. */
struct operand {
    const char *file;
    uint64_t first, last, id;
    int ranges;
};

static int raw_ranges(FILE *file, const struct operand *ranges, int count) {
    struct literal_scan pending = {0};
    struct literal_scan *scan = !track_batch && getenv("COPS_READ_SESSION") ? &pending : NULL;
    uint64_t span = line_start;
    char buf[32768];
    uint64_t line = 1;
    int i = 0;
    int fd = fileno(file);
    while (i < count) {
        ssize_t received = read(fd, buf, sizeof(buf));
        if (received < 0 && errno == EINTR) continue;
        if (received < 0) { perror("cops-read"); return 1; }
        if (!received) break;
        size_t n = (size_t)received;
        if (count == 1 && ranges[0].first == 1 && ranges[0].last == UINT64_MAX) {
            if (!raw_output(scan, buf, n)) return 1;
            continue;
        }
        size_t stop = 0;
        while (stop < n && i < count) {
            size_t start = stop;
            bool selected = line >= ranges[i].first;
            uint64_t through = selected ? ranges[i].last : ranges[i].first - 1;
            uint64_t breaks;
            stop += line_span(buf + start, n - start, through - line + 1, &breaks);
            line += breaks;
            if (selected && !raw_output(scan, buf + start, stop - start)) return 1;
            if (line > ranges[i].last) ++i;
        }
    }
    if (scan && (scan->found || literal_line(scan))) fputs(literal_warning, stderr);
    raw_span(span, written);
    return fflush(stdout) ? 1 : 0;
}

#ifdef COPS_AVX2
/* Skip blocks of printable ASCII with ordinary source whitespace. Leave
   every other byte for the strict UTF-8 and control character checks. */
__attribute__((target("avx2")))
static const unsigned char *ascii_prefix(const unsigned char *p, const unsigned char *end) {
    while (end - p >= 32) {
        __m256i v = _mm256_loadu_si256((const __m256i *)p);
        __m256i special = _mm256_or_si256(_mm256_cmpgt_epi8(_mm256_set1_epi8(32), v),
                                         _mm256_cmpeq_epi8(v, _mm256_set1_epi8(127)));
        __m256i allowed = _mm256_or_si256(
            _mm256_or_si256(_mm256_cmpeq_epi8(v, _mm256_set1_epi8('\t')),
                            _mm256_cmpeq_epi8(v, _mm256_set1_epi8('\n'))),
            _mm256_or_si256(_mm256_cmpeq_epi8(v, _mm256_set1_epi8('\f')),
                            _mm256_cmpeq_epi8(v, _mm256_set1_epi8('\r'))));
        if (!_mm256_testc_si256(allowed, special)) break;
        p += 32;
    }
    return p;
}
#endif

/* Only ordinary UTF-8 text can acquire references. */
static bool text_bytes(const unsigned char *p, size_t size) {
    const unsigned char *end = p + size;
#ifdef COPS_AVX2
    const unsigned char *resume = __builtin_cpu_supports("avx2") ? p : end;
#endif
    while (p < end) {
#ifdef COPS_AVX2
        if (p >= resume) {
            p = ascii_prefix(p, end);
            if (p == end) break;
            resume = end - p > 192 ? p + 192 : end;
        }
#endif
        unsigned c = *p++;
        if (c < 128) {
            if ((c < 32 && c != '\n' && c != '\t' && c != '\r' && c != '\f') || c == 127)
                return false;
            continue;
        }
        unsigned tail = c < 224 ? 1 : c < 240 ? 2 : 3;
        if (c < 194 || c > 244 || (size_t)(end - p) < tail) return false;
        if ((c == 224 && *p < 160) || (c == 237 && *p >= 160) ||
            (c == 240 && *p < 144) || (c == 244 && *p >= 144)) return false;
        for (unsigned i = 0; i < tail; ++i)
            if ((*p++ & 192) != 128) return false;
    }
    return true;
}

static bool load_history(struct history *s, bool create) {
    struct stat st;
    const char *name = getenv("COPS_READ_SESSION");
    if (!name || *name != '/') return false;
    int dir = open(name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
    if (dir < 0) return false;
    /* A private subdirectory can inherit setgid without granting group access. */
    if (!fstat(dir, &st) && st.st_uid == geteuid() && (st.st_mode & 07777 & ~S_ISGID) == 0700) {
        int flags = create ? O_RDWR | O_CREAT : O_RDONLY;
        s->fd = openat(dir, "source-history-v1", flags | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0600);
    }
    close(dir);
    if (s->fd < 0 || fstat(s->fd, &st) || !S_ISREG(st.st_mode) || st.st_nlink != 1 ||
        st.st_uid != geteuid() || (st.st_mode & 07777) != 0600 ||
        flock(s->fd, create ? LOCK_EX : LOCK_SH) || fstat(s->fd, &st) ||
        st.st_size < 0 || st.st_size > HISTORY_LIMIT) return false;
    s->bytes = (size_t)st.st_size;
    if (!s->bytes) return true;
    s->map = mmap(NULL, s->bytes, PROT_READ, MAP_PRIVATE, s->fd, 0);
    if (s->map == MAP_FAILED) return false;
    size_t offset = 0;
    while (offset < s->bytes) {
        if (s->count == RECORD_LIMIT || s->bytes - offset < sizeof(struct header)) return false;
        struct record *r = &s->records[s->count];
        memcpy(&r->h, s->map + offset, sizeof(r->h));
        offset += sizeof(r->h);
        if ((r->h.magic != RECORD_MAGIC && r->h.magic != INDEXED_MAGIC) ||
            !r->h.count || r->h.count > LINE_LIMIT ||
            !r->h.first || (uint64_t)r->h.first + r->h.count > SOURCE_LIMIT + 2 ||
            !r->h.data_size || r->h.data_size > SOURCE_LIMIT || !r->h.path_size ||
            r->h.path_size > PATH_MAX || s->bytes - offset < (size_t)r->h.path_size + r->h.data_size)
            return false;
        r->path = s->map + offset;
        r->data = r->path + r->h.path_size;
        offset += (size_t)r->h.path_size + r->h.data_size;
        if (r->h.magic == INDEXED_MAGIC) {
            size_t bytes = (r->h.count + 7) / 8;
            if (s->bytes - offset < bytes) return false;
            r->unique = (const unsigned char *)s->map + offset;
            offset += bytes;
        }
        ++s->count;
    }
    return true;
}

static void close_history(struct history *s) {
    if (s->map && s->map != MAP_FAILED) munmap(s->map, s->bytes);
    if (s->fd >= 0) close(s->fd);
}

static size_t next_line(const char *data, size_t start, size_t end) {
    const char *nl = memchr(data + start, '\n', end - start);
    return nl ? (size_t)(nl - data) + 1 : end;
}

static size_t line_offset(struct record *r, unsigned line) {
    if (!r->cursor_line || r->cursor_line > line) {
        r->cursor = 0;
        r->cursor_line = r->h.first;
    }
    uint64_t count;
    r->cursor += line_span(r->data + r->cursor, r->h.data_size - r->cursor,
                           line - r->cursor_line, &count);
    r->cursor_line = line;
    return r->cursor;
}

static int recover(struct history *s, uint64_t id, uint64_t first, uint64_t last) {
    int status = 1;
    if (id <= s->count) {
        struct record *r = &s->records[id - 1];
        uint64_t begin = r->h.first, end = begin + r->h.count - 1;
        if (!first) { first = begin; last = end; }
        if (first >= begin && last <= end) {
            size_t left = line_offset(r, (unsigned)first), right = r->h.data_size;
            if (last != end) {
                uint64_t count;
                right = left + line_span(r->data + left, right - left, last - first + 1, &count);
            }
            status = !output(r->data + left, right - left) || fflush(stdout);
        }
    }
    if (status) fputs("cops-read: reference unavailable\n", stderr);
    return status;
}

/* A conservative byte/word floor avoids replacing cheap whitespace or small snippets. */
static bool worthwhile(const char *p, size_t n, size_t marker) {
    if (n < MIN_REFERENCE_BYTES || n <= marker) return false;
    if (n > 128 * (marker + 1)) return true;
    size_t words = 0;
    /* One whitespace-delimited word can be a whole call or a JSON row.
       Count the names between separators, not the punctuation itself. */
    bool space = true, in_word = false;
    for (size_t i = 0; i < n; ++i) {
        unsigned char c = (unsigned char)p[i];
        bool word = isalnum(c) || c >= 128;
        if (((space && c > ' ') || (word && !in_word)) && ++words > marker + 1) return true;
        space = c <= ' ';
        in_word = word;
    }
    return false;
}

struct origin {
    int id;
    unsigned line;
};

static size_t match(struct record *r, int id, unsigned first, size_t count,
                    const char *data, const size_t *lines, struct origin *owners) {
    unsigned line = first > r->h.first ? first : r->h.first;
    size_t at = line_offset(r, line), found = 0;
    for (; line < r->h.first + r->h.count && line < first + count; ++line) {
        size_t next = next_line(r->data, at, r->h.data_size);
        size_t i = line - first, n = lines[i + 1] - lines[i];
        if (!owners[i].id) {
            owners[i].id = n == next - at && !memcmp(data + lines[i], r->data + at, n) ? id : -1;
            owners[i].line = line;
            ++found;
        }
        at = next;
    }
    return found;
}

/* Only the newest overlapping record may answer a repeat directly. Check
   complete line boundaries as well as bytes, including the final LF. */
static bool unchanged(struct record *r, unsigned first, size_t count,
                      const char *data, size_t n) {
    unsigned end = r->h.first + r->h.count;
    if (r->h.first > first || first + count > end) return false;
    size_t offset = line_offset(r, first), left = r->h.data_size - offset;
    if (first + count == end ? n != left : n >= left || data[n - 1] != '\n') return false;
    return !memcmp(r->data + offset, data, n);
}

/* Open-addressed slots hold line numbers. Keep the full hashes and
   uniqueness flags once per source line instead of once per table slot. */
struct index {
    unsigned *slots;
    uint64_t *hashes;
    bool *unique;
    size_t mask;
    bool attempted, ready;
};

/* Hashes locate candidates. Every referenced byte is checked before emission. */
static uint64_t line_hash(const char *data, size_t n) {
    uint64_t h = UINT64_C(14695981039346656037);
    for (size_t i = 0; i < n; ++i) h = (h ^ (unsigned char)data[i]) * UINT64_C(1099511628211);
    return h;
}

static unsigned *slot(const struct index *index, uint64_t hash) {
    for (unsigned i = 0; i < 32; ++i) {
        unsigned *p = &index->slots[(hash + i) & index->mask];
        if (!*p || index->hashes[*p] == hash) return p;
    }
    return NULL;
}

static bool index_source(struct index *index, const char *data, size_t n) {
    if (index->attempted) return index->ready;
    index->attempted = true;
    size_t count = block_newlines(data, n) + (data[n - 1] != '\n');
    if (count > LINE_LIMIT) return false;
    size_t cap = 16;
    while (cap < count * 4) cap *= 2;
    index->mask = cap - 1;
    index->slots = calloc(cap, sizeof(*index->slots));
    index->hashes = malloc((count + 1) * sizeof(*index->hashes));
    index->unique = calloc(count + 1, sizeof(*index->unique));
    if (!index->slots || !index->hashes || !index->unique) return false;
    unsigned line = 1;
    for (size_t i = 0; i < n; ++line) {
        size_t end = next_line(data, i, n);
        uint64_t hash = line_hash(data + i, end - i);
        unsigned *p = slot(index, hash);
        if (!p) return false;
        if (*p) index->unique[*p] = false;
        else {
            *p = line;
            index->hashes[line] = hash;
            index->unique[line] = true;
        }
        i = end;
    }
    index->ready = true;
    return true;
}

static bool same_line(const struct record *r, const size_t *past, size_t j,
                      const char *data, const size_t *lines, size_t i) {
    size_t n = lines[i + 1] - lines[i];
    return past[j + 1] - past[j] == n && !memcmp(r->data + past[j], data + lines[i], n);
}

static bool continues(const struct origin *at) {
    return at->id > 0 && at->id == at[-1].id && at->line == at[-1].line + 1;
}

/* A shifted run needs a unique line in both whole-file versions. Don't
   split a previous match just to supply one more line. Return the number
   of lines still missing. */
static size_t shifted(const struct record *r, int id, unsigned first, size_t count,
                      const char *data, const size_t *lines, const struct index *index,
                      struct origin *owners, size_t missing) {
    size_t *past = malloc(((size_t)r->h.count + 1) * sizeof(*past));
    if (!past) return missing;
    past[0] = 0;
    for (size_t j = 0; j < r->h.count; ++j)
        past[j + 1] = next_line(r->data, past[j], r->h.data_size);
    size_t floor = 0;
    for (size_t j = 0; j < r->h.count; ++j) {
        if (!(r->unique[j / 8] & (1u << (j % 8)))) continue;
        const unsigned *p = slot(index, line_hash(r->data + past[j], past[j + 1] - past[j]));
        if (!p || !index->unique[*p] || *p < first || *p >= first + count || *p == r->h.first + j) continue;
        size_t i = *p - first;
        if ((owners[i].id > 0 && owners[i].line != *p) ||
            !same_line(r, past, j, data, lines, i)) continue;
        size_t left = j, dest = i;
        while (left > floor && dest && same_line(r, past, left - 1, data, lines, dest - 1)) {
            --left;
            --dest;
        }
        size_t right = j + 1, end = i + 1;
        while (right < r->h.count && end < count && same_line(r, past, right, data, lines, end)) {
            ++right;
            ++end;
        }
        if (lines[end] - lines[dest] >= MIN_REFERENCE_BYTES) {
            size_t supplied = 0, joins = 0;
            for (size_t k = dest; k < end; ++k) {
                supplied += owners[k].id <= 0;
                joins += k > dest && !continues(&owners[k]);
            }
            size_t splits = (dest && continues(&owners[dest])) + (end < count && continues(&owners[end]));
            if (supplied > splits || joins > splits) {
                missing -= supplied;
                for (size_t k = 0; k < right - left; ++k)
                    owners[dest + k] = (struct origin){id, (unsigned)(r->h.first + left + k)};
            }
        }
        floor = right;
        j = right - 1;
    }
    free(past);
    return missing;
}

static bool emit(const struct history *s, int id, unsigned old, size_t count,
                 const char *data, size_t size) {
    if (id > 0) {
        const struct header *h = &s->records[id - 1].h;
        char marker[80];
        size_t len;
        if (old == h->first && count == h->count)
            len = (size_t)snprintf(marker, sizeof(marker), "@%d\n", id);
        else
            len = (size_t)snprintf(marker, sizeof(marker), "@%d:%u-%zu\n", id, old, old + count - 1);
        if (worthwhile(data, size, len)) return output(marker, len);
    }
    return output(data, size);
}

static bool projection(const struct history *s, size_t count, const char *data,
                       const size_t *lines, const struct origin *owners) {
    size_t i = 0;
    while (i < count) {
        int id = owners[i].id;
        unsigned old = owners[i].line;
        size_t j = i + 1;
        while (j < count && owners[j].id == id && (id <= 0 || owners[j].line == old + j - i)) ++j;
        if (!emit(s, id, old, j - i, data + lines[i], lines[j] - lines[i])) return false;
        i = j;
    }
    return fflush(stdout) == 0;
}

/* Add a record only after stdout succeeds. A torn final write blocks future compression;
   all previously published immutable records remain recoverable. */
static size_t remember(struct history *s, const struct stat *st, const char *path, unsigned first,
                     unsigned count, const char *data, size_t size, unsigned char *unique) {
    struct header h = {.device = st->st_dev, .inode = st->st_ino, .magic = unique ? INDEXED_MAGIC : RECORD_MAGIC,
                       .first = first, .count = count, .path_size = (uint32_t)strlen(path),
                       .data_size = (uint32_t)size};
    struct iovec vec[] = {{&h, sizeof(h)}, {(void *)path, h.path_size}, {(void *)data, size},
                          {unique, (count + 7) / 8}};
    if (lseek(s->fd, 0, SEEK_END) < 0) return 0;
    ssize_t n;
    do n = writev(s->fd, vec, unique ? 4 : 3); while (n < 0 && errno == EINTR);
    size_t expected = sizeof(h) + h.path_size + size + (unique ? vec[3].iov_len : 0);
    return n == (ssize_t)expected ? expected : 0;
}

/* Ordered ranges share one snapshot and one history lock. New records
   cannot cover a later, disjoint range or supply a unique moved line in
   this same snapshot. Count them toward both limits without remapping. */
struct source {
    struct stat st;
    char *path, *data;
    size_t size;
    struct index index;
    struct history history;
    bool loaded, valid;
    size_t additions, growth, scanned;
};

static bool writable(struct source *src) {
    if (!src->loaded) {
        src->loaded = true;
        src->valid = load_history(&src->history, true);
    }
    return src->valid && src->history.count + src->additions < RECORD_LIMIT &&
           src->history.bytes + src->growth <=
               HISTORY_LIMIT - SOURCE_LIMIT - LINE_LIMIT / 8 - PATH_MAX - sizeof(struct header);
}

static size_t overlap(const struct history *s, size_t before, const char *path,
                      size_t path_size, unsigned first, size_t count) {
    for (size_t k = before; k > 0; --k) {
        const struct record *r = &s->records[k - 1];
        if (first < r->h.first + r->h.count && first + count > r->h.first &&
            r->h.path_size == path_size && !memcmp(path, r->path, path_size)) return k;
    }
    return 0;
}

static int deliver(struct source *src, unsigned first, size_t count, size_t begin, size_t end) {
    const char *data = src->data, *path = src->path;
    size_t *lines = NULL;
    struct origin *owners = NULL;
    unsigned char *unique = NULL;
    struct history *s = &src->history;
    int status = 0;
    struct literal_scan scan = {0};
    literal_handles(&scan, data + begin, end - begin);
    bool literal = scan.found || literal_line(&scan);
    if (literal) {
        if (track_batch) raw_span(written, written + end - begin);
        else fputs(literal_warning, stderr);
    }
    if (count > LINE_LIMIT || !path || !writable(src)) {
        status = !output(data + begin, end - begin) || fflush(stdout);
        goto done;
    }
    size_t path_size = strlen(path);
    size_t latest = overlap(s, s->count, path, path_size, first, count);
    if (latest && unchanged(&s->records[latest - 1], first, count, data + begin, end - begin)) {
        status = !emit(s, literal ? 0 : (int)latest, first, count, data + begin, end - begin) ||
                 fflush(stdout);
        goto done;
    }
    bool movable = !literal && end - begin >= MIN_REFERENCE_BYTES;
    bool fresh = true;
    size_t missing = count;
    if (latest || (movable && s->count)) {
        lines = malloc((count + 1) * sizeof(*lines));
        owners = calloc(count, sizeof(*owners));
        if (!lines || !owners) {
            status = !output(data + begin, end - begin) || fflush(stdout);
            goto done;
        }
        lines[0] = begin;
        for (size_t i = 0; i < count; ++i) lines[i + 1] = next_line(data, lines[i], end);
        size_t remaining = count;
        for (size_t k = latest; k; k = overlap(s, k - 1, path, path_size, first, count)) {
            remaining -= match(&s->records[k - 1], (int)k, first, count, data, lines, owners);
            if (!remaining) break;
        }
        for (size_t i = 0; i < count; ++i) missing -= owners[i].id > 0;
        fresh = missing != 0;
    }
    if (fresh && movable && index_source(&src->index, data, src->size)) {
        unique = calloc((count + 7) / 8, 1);
        if (unique) {
            for (size_t i = 0; i < count; ++i)
                if (src->index.unique[first + i]) unique[i / 8] |= 1u << (i % 8);
        }
        /* Charge every history scan to this operand, including a second
           pass over the same record for another disjoint range. */
        for (size_t k = s->count; k > 0 && missing; --k) {
            struct record *r = &s->records[k - 1];
            if (!r->unique || r->h.path_size != path_size || memcmp(path, r->path, path_size)) continue;
            if (r->h.data_size > SHIFT_BUDGET - src->scanned) break;
            src->scanned += r->h.data_size;
            missing = shifted(r, (int)k, (unsigned)first, count, data, lines, &src->index, owners, missing);
        }
    }
    if (literal || !lines)
        status = !output(data + begin, end - begin) || fflush(stdout);
    else
        status = !projection(s, count, data, lines, owners);
    if (!status && fresh) {
        size_t bytes = remember(s, &src->st, path, first, (unsigned)count, data + begin, end - begin, unique);
        if (!bytes) src->valid = false;
        else {
            src->growth += bytes;
            ++src->additions;
        }
    }
done:
    free(unique);
    free(lines);
    free(owners);
    return status;
}

static int source(FILE *file, const struct operand *item) {
    struct source src = {.history = {.fd = -1}};
    int fd = fileno(file);
    if (fstat(fd, &src.st) || !S_ISREG(src.st.st_mode) || src.st.st_size <= 0 ||
        src.st.st_size > SOURCE_LIMIT) return raw_ranges(file, item, item->ranges);
    src.size = (size_t)src.st.st_size;
    src.data = malloc(src.size + 1);
    if (!src.data || pread(fd, src.data, src.size + 1, 0) != (ssize_t)src.size) {
        free(src.data);
        return raw_ranges(file, item, item->ranges);
    }
    bool text = text_bytes((unsigned char *)src.data, src.size);
    if (text && item->first <= src.size) {
        struct stat named;
        src.path = realpath(item->file, NULL);
        if (src.path && (strlen(src.path) > PATH_MAX || stat(src.path, &named) ||
                         named.st_dev != src.st.st_dev || named.st_ino != src.st.st_ino)) {
            free(src.path);
            src.path = NULL;
        }
    }
    int status = 0;
    uint64_t line = 1;
    size_t pos = 0;
    for (int i = 0; i < item->ranges && !status; ++i) {
        uint64_t breaks;
        pos += line_span(src.data + pos, src.size - pos, item[i].first - line, &breaks);
        if (pos == src.size) {
            raw_span(line_start, written);
            break;
        }
        size_t begin = pos;
        pos += line_span(src.data + pos, src.size - pos, item[i].last - item[i].first + 1, &breaks);
        size_t count = (size_t)breaks + (src.data[pos - 1] != '\n');
        /* A missing final LF can join two operands into a literal handle. */
        if (track_batch && (!text || line_start != written)) {
            uint64_t start = line_start;
            status = !output(src.data + begin, pos - begin) || fflush(stdout);
            raw_span(start, written);
        } else {
            status = deliver(&src, (unsigned)item[i].first, count, begin, pos);
        }
        line = item[i].first + count;
    }
    close_history(&src.history);
    free(src.index.slots);
    free(src.index.hashes);
    free(src.index.unique);
    free(src.path);
    free(src.data);
    return status;
}

static bool range_word(const char *s) {
    return (*s >= '0' && *s <= '9') || (*s == '-' && strcmp(s, "--") != 0);
}

static bool span_word(const char *s) {
    return *s >= '0' && *s <= '9' && strchr(s, '-') != NULL;
}

static int parse(int argc, char **argv, struct operand *items) {
    int count = 0;
    for (int i = 1; i < argc;) {
        bool literal = !strcmp(argv[i], "--");
        if (literal && ++i == argc) return 0;
        const char *name = argv[i++];
        struct operand *item = &items[count++];
        item->ranges = 1;
        if (!literal && handle(name, &item->id, &item->first, &item->last)) continue;
        item->file = name;
        item->first = 1;
        item->last = UINT64_MAX;
        if (i < argc && span_word(argv[i])) {
            uint64_t previous = 0;
            struct operand *span = item;
            for (;;) {
                const char *p = argv[i++];
                if (!number(&p, &span->first) || *p++ != '-' || !number(&p, &span->last) ||
                    *p || span->first <= previous || span->last < span->first) return 0;
                previous = span->last;
                if (i == argc || !span_word(argv[i])) break;
                span = &items[count++];
                ++item->ranges;
            }
        } else if (i < argc && range_word(argv[i])) {
            const char *p = argv[i++];
            if (!number(&p, &item->first) || *p) return 0;
            if (i < argc && range_word(argv[i])) {
                p = argv[i++];
                if (!number(&p, &item->last) || *p || item->last < item->first) return 0;
            }
        }
    }
    return count;
}

static int recover_batch(const struct operand *items, int count) {
    struct history s = {.fd = -1};
    /* An incomplete tail cannot invalidate earlier IDs. */
    load_history(&s, false);
    int status = 0;
    for (int i = 0; i < count && !status; ++i) {
        uint64_t start = line_start;
        status = recover(&s, items[i].id, items[i].first, items[i].last);
        raw_span(start, written);
    }
    close_history(&s);
    return status;
}

static int read_operand(const struct operand *item) {
    FILE *file = fopen(item->file, "rb");
    if (!file) { perror(item->file); return 1; }
    int status = !getenv("COPS_READ_SESSION") || (item->ranges == 1 && line_start != written)
               ? raw_ranges(file, item, item->ranges) : source(file, item);
    if (fclose(file)) status = 1;
    return status;
}

int main(int argc, char **argv) {
    struct operand *items = calloc((size_t)argc, sizeof(*items));
    if (!items) { perror("cops-read"); return 1; }
    int count = parse(argc, argv, items);
    if (!count) {
        fputs("usage: cops-read FILE [FIRST [LAST] | A-B ...] ... | cops-read @ID ...\n", stderr);
        free(items);
        return 2;
    }
    /* A recovery-only batch always writes literal bytes. */
    if (count > 1 && getenv("COPS_READ_SESSION")) {
        for (int i = 0; i < count; ++i)
            if (items[i].file) track_batch = true;
    }
    int status = 0;
    for (int i = 0; i < count && !status;) {
        if (items[i].file) {
            status = read_operand(&items[i]);
            i += items[i].ranges;
        } else {
            int first = i++;
            while (i < count && !items[i].file) ++i;
            status = recover_batch(items + first, i - first);
        }
    }
    free(items);
    return status;
}
