/* Session-local references for line ranges previously delivered on stdout. */
#define _XOPEN_SOURCE 700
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
#define SHIFT_LINES 8
#define SHIFT_BYTES 256
#define SHIFT_BUDGET (2 * SOURCE_LIMIT)

struct record {
    struct header h;
    const char *path, *data;
    const unsigned char *unique;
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
    if (track_batch && end > start)
        fprintf(stderr, "cops-read: raw bytes [%" PRIu64 ",%" PRIu64 ")\n", start, end);
}

static bool handle(const char *p, uint64_t *id, uint64_t *first, uint64_t *last) {
    if (*p++ != '@' || !number(&p, id)) return false;
    *first = *last = 0;
    if (!*p) return true;
    return *p++ == ':' && number(&p, first) && *p++ == '-' && number(&p, last) &&
           !*p && *first <= *last;
}

/* Also handles pipes and files too large for the history, with bounded memory. */
struct operand {
    const char *file;
    uint64_t first, last, id;
    int ranges;
};

static int raw_ranges(FILE *file, const struct operand *ranges, int count) {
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
            if (!output(buf, n)) return 1;
            continue;
        }
        size_t stop = 0;
        while (stop < n && i < count) {
            size_t start = stop;
            bool selected = line >= ranges[i].first;
            uint64_t through = selected ? ranges[i].last : ranges[i].first - 1;
            do {
                const char *nl = memchr(buf + stop, '\n', n - stop);
                stop = nl ? (size_t)(nl - buf) + 1 : n;
                if (nl) ++line;
            } while (stop < n && line <= through);
            if (selected && !output(buf + start, stop - start)) return 1;
            if (line > ranges[i].last) ++i;
        }
    }
    raw_span(span, written);
    return fflush(stdout) ? 1 : 0;
}

static int raw(FILE *file, uint64_t first, uint64_t last) {
    struct operand range = {.first = first, .last = last};
    return raw_ranges(file, &range, 1);
}

/* Only ordinary UTF-8 text can acquire references. */
static bool text_bytes(const unsigned char *p, size_t size) {
    const unsigned char *end = p + size;
    while (p < end) {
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
    if (!fstat(dir, &st) && st.st_uid == geteuid() && (st.st_mode & 07777) == 0700) {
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

static int recover(uint64_t id, uint64_t first, uint64_t last) {
    struct history s = {.fd = -1};
    /* An incomplete tail from an interrupted append cannot invalidate earlier IDs. */
    load_history(&s, false);
    int status = 1;
    if (id <= s.count) {
        const struct record *r = &s.records[id - 1];
        uint64_t begin = r->h.first, end = begin + r->h.count - 1;
        if (!first) { first = begin; last = end; }
        if (first >= begin && last <= end) {
            size_t left = 0, right;
            for (uint64_t i = begin; i < first; ++i)
                left = next_line(r->data, left, r->h.data_size);
            right = left;
            for (uint64_t i = first; i <= last; ++i)
                right = next_line(r->data, right, r->h.data_size);
            status = !output(r->data + left, right - left) || fflush(stdout);
        }
    }
    close_history(&s);
    if (status) fputs("cops-read: reference unavailable\n", stderr);
    return status;
}

/* If a source line looks like a handle, leave the entire projection literal. */
static bool literal_handles(const char *data, size_t n) {
    const char *p = data, *end = data + n;
    while ((p = memchr(p, '@', (size_t)(end - p)))) {
        if (p == data || p[-1] == '\n') {
            const char *nl = memchr(p, '\n', (size_t)(end - p));
            size_t len = (size_t)((nl ? nl : end) - p);
            if (len && p[len - 1] == '\r') --len;
            char token[80];
            if (len < sizeof(token)) {
                uint64_t id, first, last;
                memcpy(token, p, len);
                token[len] = 0;
                if (handle(token, &id, &first, &last)) return true;
            }
        }
        ++p;
    }
    return false;
}

/* A conservative byte/word floor avoids replacing cheap whitespace or small snippets. */
static bool worthwhile(const char *p, size_t n, size_t marker) {
    if (n < 48 || n <= marker) return false;
    if (n > 128 * (marker + 1)) return true;
    size_t words = 0;
    bool between = true;
    for (size_t i = 0; i < n; ++i) {
        bool space = (unsigned char)p[i] <= ' ';
        if (between && !space && ++words > marker + 1) return true;
        between = space;
    }
    return false;
}

struct origin {
    int id;
    unsigned line;
};

static void match(const struct record *r, int id, unsigned first, size_t count,
                  const char *data, const size_t *lines, struct origin *owners) {
    size_t at = 0;
    for (unsigned j = 0; j < r->h.count; ++j) {
        unsigned line = r->h.first + j;
        if (line >= first + count) break;
        size_t next = next_line(r->data, at, r->h.data_size);
        if (line >= first) {
            size_t i = line - first, n = lines[i + 1] - lines[i];
            if (!owners[i].id) {
                owners[i].id = n == next - at && !memcmp(data + lines[i], r->data + at, n) ? id : -1;
                owners[i].line = line;
            }
        }
        at = next;
    }
}

struct anchor {
    uint64_t hash;
    unsigned line; /* 0 = empty; UINT_MAX = repeated somewhere in the file. */
};

struct index {
    struct anchor *slots;
    size_t mask;
};

/* Hashes locate candidates; every referenced byte is checked before emission. */
static struct anchor *slot(const struct index *index, const char *data, size_t n) {
    uint64_t h = UINT64_C(14695981039346656037);
    for (size_t i = 0; i < n; ++i) h = (h ^ (unsigned char)data[i]) * UINT64_C(1099511628211);
    for (unsigned i = 0; i < 32; ++i) {
        struct anchor *a = &index->slots[(h + i) & index->mask];
        if (!a->line || a->hash == h) {
            if (!a->line) a->hash = h;
            return a;
        }
    }
    return NULL;
}

static bool index_source(struct index *index, const char *data, size_t n) {
    size_t count = 0;
    for (size_t i = 0; i < n; i = next_line(data, i, n))
        if (++count > LINE_LIMIT) return false;
    size_t cap = 16;
    while (cap < count * 4) cap *= 2;
    index->mask = cap - 1;
    index->slots = calloc(cap, sizeof(*index->slots));
    if (!index->slots) return false;
    unsigned line = 1;
    for (size_t i = 0; i < n; ++line) {
        size_t end = next_line(data, i, n);
        struct anchor *a = slot(index, data + i, end - i);
        if (!a) return false;
        a->line = a->line ? UINT_MAX : line;
        i = end;
    }
    return true;
}

static bool same_line(const struct record *r, const size_t *past, size_t j,
                      const char *data, const size_t *lines, size_t i) {
    size_t n = lines[i + 1] - lines[i];
    return past[j + 1] - past[j] == n && !memcmp(r->data + past[j], data + lines[i], n);
}

/* A shifted run needs a unique line in both whole-file versions. Extend contiguously
   inside the prior delivered extent, visiting each old line at most a few times. */
static void shifted(const struct record *r, int id, unsigned first, size_t count,
                    const char *data, const size_t *lines, const struct index *index,
                    struct origin *owners) {
    size_t *past = malloc(((size_t)r->h.count + 1) * sizeof(*past));
    if (!past) return;
    past[0] = 0;
    for (size_t j = 0; j < r->h.count; ++j)
        past[j + 1] = next_line(r->data, past[j], r->h.data_size);
    size_t floor = 0;
    for (size_t j = 0; j < r->h.count; ++j) {
        if (!(r->unique[j / 8] & (1u << (j % 8)))) continue;
        struct anchor *a = slot(index, r->data + past[j], past[j + 1] - past[j]);
        if (!a || a->line < first || a->line >= first + count || a->line == r->h.first + j) continue;
        size_t i = a->line - first;
        if ((owners[i].id > 0 && owners[i].line != a->line) ||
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
        if (right - left >= SHIFT_LINES && lines[end] - lines[dest] >= SHIFT_BYTES) {
            for (size_t k = 0; k < right - left; ++k)
                owners[dest + k] = (struct origin){id, (unsigned)(r->h.first + left + k)};
        }
        floor = right;
        j = right - 1;
    }
    free(past);
}

static bool projection(const struct history *s, size_t count, const char *data,
                       const size_t *lines, const struct origin *owners) {
    size_t i = 0;
    while (i < count) {
        int id = owners[i].id;
        unsigned old = owners[i].line;
        size_t j = i + 1;
        while (j < count && owners[j].id == id && (id <= 0 || owners[j].line == old + j - i)) ++j;
        size_t n = lines[j] - lines[i];
        char marker[80];
        if (id > 0) {
            const struct header *h = &s->records[id - 1].h;
            size_t len;
            if (old == h->first && j - i == h->count)
                len = (size_t)snprintf(marker, sizeof(marker), "@%d\n", id);
            else
                len = (size_t)snprintf(marker, sizeof(marker), "@%d:%u-%zu\n", id, old, old + j - i - 1);
            if (worthwhile(data + lines[i], n, len)) {
                if (!output(marker, len)) return false;
                i = j;
                continue;
            }
        }
        if (!output(data + lines[i], n)) return false;
        i = j;
    }
    return fflush(stdout) == 0;
}

/* Add a record only after stdout succeeds. A torn final write blocks future compression;
   all previously published immutable records remain recoverable. */
static void remember(struct history *s, const struct stat *st, const char *path, unsigned first,
                     unsigned count, const char *data, size_t size, unsigned char *unique) {
    struct header h = {.device = st->st_dev, .inode = st->st_ino, .magic = unique ? INDEXED_MAGIC : RECORD_MAGIC,
                       .first = first, .count = count, .path_size = (uint32_t)strlen(path),
                       .data_size = (uint32_t)size};
    struct iovec vec[] = {{&h, sizeof(h)}, {(void *)path, h.path_size}, {(void *)data, size},
                          {unique, (count + 7) / 8}};
    if (lseek(s->fd, 0, SEEK_END) < 0) return;
    while (writev(s->fd, vec, unique ? 4 : 3) < 0 && errno == EINTR) {}
}

static int source(FILE *file, const char *name, uint64_t first, uint64_t last) {
    struct stat st;
    if (!getenv("COPS_READ_SESSION") || fstat(fileno(file), &st) || !S_ISREG(st.st_mode) ||
        st.st_size <= 0 || st.st_size > SOURCE_LIMIT) return raw(file, first, last);
    size_t size = (size_t)st.st_size;
    char *data = malloc(size + 1);
    if (!data) return raw(file, first, last);
    ssize_t n = pread(fileno(file), data, size + 1, 0);
    if (n != (ssize_t)size || !text_bytes((unsigned char *)data, size)) {
        free(data);
        return raw(file, first, last);
    }
    size_t begin = 0, end;
    uint64_t line = 1;
    while (line < first && begin < size) { begin = next_line(data, begin, size); ++line; }
    end = begin;
    size_t count = 0;
    while (end < size && line <= last) { end = next_line(data, end, size); ++line; ++count; }
    size_t *lines = NULL;
    struct origin *owners = NULL;
    struct index index = {0};
    unsigned char *unique = NULL;
    char *path = NULL;
    struct history s = {.fd = -1};
    int status = 0;
    if (!count) goto done;
    bool literal = literal_handles(data + begin, end - begin);
    if (literal) {
        if (track_batch) raw_span(written, written + end - begin);
        else fputs("cops-read: literal handles; raw stdout\n", stderr);
    }
    struct stat named;
    if (count > LINE_LIMIT || !(path = realpath(name, NULL)) || strlen(path) > PATH_MAX ||
        stat(path, &named) || named.st_dev != st.st_dev || named.st_ino != st.st_ino ||
        !load_history(&s, true) || s.count >= RECORD_LIMIT ||
        s.bytes > HISTORY_LIMIT - SOURCE_LIMIT - LINE_LIMIT / 8 - PATH_MAX - sizeof(struct header) ||
        !(lines = malloc((count + 1) * sizeof(*lines))) || !(owners = calloc(count, sizeof(*owners)))) {
        status = !output(data + begin, end - begin) || fflush(stdout);
        goto done;
    }
    lines[0] = begin;
    for (size_t i = 0; i < count; ++i) lines[i + 1] = next_line(data, lines[i], end);
    for (size_t k = s.count; k > 0; --k) {
        struct record *r = &s.records[k - 1];
        if (first < (uint64_t)r->h.first + r->h.count && first + count > r->h.first &&
            r->h.path_size == strlen(path) && !memcmp(path, r->path, r->h.path_size))
            match(r, (int)k, (unsigned)first, count, data, lines, owners);
    }
    bool fresh = false;
    for (size_t i = 0; i < count && !fresh; ++i) fresh = owners[i].id <= 0;
    if (fresh && !literal && count >= SHIFT_LINES && end - begin >= SHIFT_BYTES &&
        index_source(&index, data, size)) {
        unique = calloc((count + 7) / 8, 1);
        if (unique) {
            for (size_t i = 0; i < count; ++i) {
                struct anchor *a = slot(&index, data + lines[i], lines[i + 1] - lines[i]);
                if (a && a->line == first + i) unique[i / 8] |= 1u << (i % 8);
            }
        }
        size_t budget = SHIFT_BUDGET;
        for (size_t k = s.count; k > 0; --k) {
            struct record *r = &s.records[k - 1];
            if (!r->unique || r->h.path_size != strlen(path) || memcmp(path, r->path, r->h.path_size)) continue;
            if (r->h.data_size > budget) break;
            budget -= r->h.data_size;
            shifted(r, (int)k, (unsigned)first, count, data, lines, &index, owners);
        }
    }
    if (literal)
        status = !output(data + begin, end - begin) || fflush(stdout);
    else
        status = !projection(&s, count, data, lines, owners);
    if (!status && fresh)
        remember(&s, &st, path, (unsigned)first, (unsigned)count, data + begin, end - begin, unique);
done:
    close_history(&s);
    free(index.slots);
    free(unique);
    free(path);
    free(lines);
    free(owners);
    free(data);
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

static int read_operand(const struct operand *item) {
    if (!item->file) {
        uint64_t start = line_start;
        int code = recover(item->id, item->first, item->last);
        raw_span(start, written);
        return code;
    }
    FILE *file = fopen(item->file, "rb");
    if (!file) { perror(item->file); return 1; }
    /* Joining two files without an LF could form a literal handle. Preserve
       the bytes on both sides and label the entire joined line as raw. */
    int status = 0;
    struct stat st;
    if (item->ranges > 1 && (!getenv("COPS_READ_SESSION") ||
        fstat(fileno(file), &st) || !S_ISREG(st.st_mode) || st.st_size <= 0 ||
        st.st_size > SOURCE_LIMIT || lseek(fileno(file), 0, SEEK_SET) < 0)) {
        status = raw_ranges(file, item, item->ranges);
    } else {
        for (int i = 0; i < item->ranges && !status; ++i) {
            if (i && lseek(fileno(file), 0, SEEK_SET) < 0) { perror(item->file); status = 1; break; }
            status = track_batch && line_start != written
                   ? raw(file, item[i].first, item[i].last)
                   : source(file, item->file, item[i].first, item[i].last);
        }
    }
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
    for (int i = 0; i < count && !status; i += items[i].ranges) status = read_operand(&items[i]);
    free(items);
    return status;
}
