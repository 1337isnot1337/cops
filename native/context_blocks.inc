#include <poll.h>
#include <stdint.h>

/* A frame names its restored line count. Only complete LF-terminated lines can be
 * referenced. Byte and row limits apply to both generated and untrusted frames. */
enum { BLOCK_BYTES = 65536, BLOCK_ROWS = 512, BLOCK_MIN_BYTES = 100, BLOCK_SHORT_BYTES = 32,
       BLOCK_BUCKETS = 1024 };

struct block_window {
    char data[BLOCK_BYTES];
    size_t ends[BLOCK_ROWS + 1], count;
};

/* A long divider may cost only two tokens. Reserve single-line references
 * for diagnostics with several words or identifiers. */
static bool block_message(const char *p, size_t n) {
    size_t words = 0, marks = 0;
    bool word = false, mark = false;
    for (size_t i = 0; i < n; ++i) {
        unsigned char c = (unsigned char)p[i];
        bool next = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') ||
                    (c >= 'A' && c <= 'Z') || c >= 128;
        if (next && !word && ++words >= 12) return true;
        bool punctuation = !next && c > ' ';
        /* A punctuation run may be one token. A space before a number
         * typically costs a separate token. */
        if ((punctuation && !mark) || (i && p[i - 1] == ' ' && isdigit(c))) ++marks;
        mark = punctuation;
        word = next;
    }
    return n < BLOCK_MIN_BYTES && words >= 5 && words + marks >= 8;
}

static bool find_blocks(const struct block_window *w, const uint32_t *hash, size_t anchor,
                        unsigned short *start, unsigned short *length) {
    size_t minimum = anchor == 1 ? 3 * BLOCK_SHORT_BYTES : 2 * BLOCK_MIN_BYTES;
    if (w->count < 2 * anchor || w->ends[w->count] < minimum) return false;
    unsigned short recent[BLOCK_BUCKETS][5] = {{0}};
    bool matched = false;
    size_t next = 0;
    for (size_t i = 0; i + anchor <= w->count; ++i) {
        uint32_t key = 0;
        for (size_t j = 0; j < anchor; ++j) key = key * 31 + hash[i + j];
        unsigned short *bucket = recent[key % BLOCK_BUCKETS];
        if (length[i]) next = i + length[i];
        if (i >= next) {
            size_t best = 0, source = 0;
            for (size_t c = 0; c < 5 && bucket[c]; ++c) {
                size_t prev = bucket[c] - 1u, n = 0;
                while (prev + n < i && i + n < w->count && !length[i + n] && hash[prev + n] == hash[i + n]) {
                    size_t bytes = w->ends[i + n + 1] - w->ends[i + n];
                    if (bytes != w->ends[prev + n + 1] - w->ends[prev + n] ||
                        memcmp(w->data + w->ends[i + n], w->data + w->ends[prev + n], bytes))
                        break;
                    ++n;
                }
                if (n > best) { best = n; source = prev; }
            }
            size_t bytes = w->ends[i + 1] - w->ends[i];
            if (best >= anchor && w->ends[i + best] - w->ends[i] >= BLOCK_MIN_BYTES &&
                (best > 1 || block_message(w->data + w->ends[i], bytes))) {
                start[i] = (unsigned short)(source + 1);
                length[i] = (unsigned short)best;
                next = i + best;
                matched = true;
            } else if (anchor == 1 && best && bytes >= BLOCK_SHORT_BYTES && bytes < BLOCK_MIN_BYTES &&
                       block_message(w->data + w->ends[i], bytes)) {
                /* Leave the second copy pending until a third pays for the frame.
                 * Never shorten a multi-line reference selected earlier. */
                start[i] = start[source] ? start[source] : (unsigned short)(source + 1);
                if (start[source]) {
                    if (!length[source]) length[source] = 1;
                    length[i] = 1;
                    matched = true;
                }
            }
        }
        /* Keep the first occurrence too. On a long run the four most
         * recent positions only let us copy up to four periods at once. */
        if (!bucket[4]) bucket[4] = bucket[3];
        memmove(bucket + 1, bucket, 3 * sizeof(*bucket));
        bucket[0] = (unsigned short)(i + 1);
    }
    return matched;
}

/* A progress message can repeat hundreds of times. Copy one earlier line
 * in a single step, without splitting a longer reference at either end. */
static bool fold_runs(const struct block_window *w, const uint32_t *hash,
                      unsigned short *start, unsigned short *length) {
    bool matched = false;
    for (size_t i = 1; i < w->count;) {
        size_t bytes = w->ends[i] - w->ends[i - 1], end = i;
        while (end < w->count && hash[end] == hash[i - 1] &&
               w->ends[end + 1] - w->ends[end] == bytes &&
               !memcmp(w->data + w->ends[i - 1], w->data + w->ends[end], bytes))
            ++end;
        size_t next = i;
        do next += length[next] ? length[next] : 1; while (next < end);
        /* Short runs must also pay for a frame and count. Blank lines
         * and long dividers often cost very few tokens. */
        const char *row = w->data + w->ends[i - 1];
        if (next == end && end - i >= 3 && w->ends[end] - w->ends[i - 1] >= BLOCK_MIN_BYTES &&
            ((end - i >= 12 && bytes > 2) || block_message(row, bytes))) {
            start[i] = 0; /* repeat the preceding row */
            length[i] = (unsigned short)(end - i);
            matched = true;
        }
        i = next;
    }
    return matched;
}

static void emit_block_window(struct block_window *w) {
    uint32_t hash[BLOCK_ROWS];
    unsigned short start[BLOCK_ROWS] = {0}, length[BLOCK_ROWS] = {0};
    for (size_t i = 0; i < w->count; ++i) {
        uint32_t h = UINT32_C(2166136261);
        for (size_t b = w->ends[i]; b < w->ends[i + 1]; ++b)
            h = (h ^ (unsigned char)w->data[b]) * UINT32_C(16777619);
        hash[i] = h;
    }
    /* Preserve the original four-line matches before filling gaps with shorter ones. */
    bool matched = find_blocks(w, hash, 4, start, length);
    if (find_blocks(w, hash, 2, start, length)) matched = true;
    if (find_blocks(w, hash, 1, start, length)) matched = true;
    if (fold_runs(w, hash, start, length)) matched = true;
    if (matched) printf("@@=%zu\n", w->count);
    for (size_t i = 0; i < w->count && !closed_pipe;) {
        if (length[i] && !start[i]) {
            printf("@@+%zu*%hu\n", i, length[i]);
            i += length[i];
        } else if (length[i]) {
            /* Neighboring warnings and notes can point to one contiguous
             * span. Every copied line must precede this reference. */
            size_t n = length[i];
            while (i + n < w->count && length[i + n] && start[i + n] == start[i] + n &&
                   start[i] - 1u + n + length[i + n] <= i)
                n += length[i + n];
            if (n == 1) printf("@@+%hu\n", start[i]);
            else printf("@@=%hu+%zu\n", start[i], n);
            i += n;
        } else {
            literal(w->data + w->ends[i], w->ends[i + 1] - w->ends[i]);
            ++i;
        }
    }
}

/* Release a quiet pipe promptly. Flush trailing partial lines literally, keeping
 * one initial '@' when a later byte is needed to decide whether it needs escaping. */
static int pack_blocks(FILE *in) {
    struct block_window w = {0};
    size_t used = 0, scanned = 0;
    bool continued = false, eof = false;
    struct pollfd fd = {.fd = fileno(in), .events = POLLIN};
    while (!closed_pipe) {
        if (continued && used) {
            char *end = memchr(w.data, '\n', used);
            size_t prefix = end ? (size_t)(end - w.data) + 1 : used;
            write_bytes(w.data, prefix);
            used -= prefix;
            memmove(w.data, w.data + prefix, used);
            continued = !end;
            if (fflush(stdout) && !closed_pipe) return 2;
        }
        while (scanned < used && w.count < BLOCK_ROWS) {
            char *end = memchr(w.data + scanned, '\n', used - scanned);
            scanned = end ? (size_t)(end - w.data) + 1 : used;
            if (end) w.ends[++w.count] = scanned;
        }
        if (!eof && w.count < BLOCK_ROWS && used < BLOCK_BYTES) {
            int wait = used && (used != 1 || w.data[0] != '@') ? 25 : -1;
            int ready = poll(&fd, 1, wait);
            if (ready < 0) { if (errno == EINTR) continue; return 2; }
            if (ready) {
                ssize_t n = read(fd.fd, w.data + used, BLOCK_BYTES - used);
                if (n < 0) { if (errno == EINTR) continue; return 2; }
                eof = n == 0;
                used += (size_t)n;
                continue;
            }
        }
        size_t complete = w.ends[w.count];
        if (w.count) emit_block_window(&w);
        if (complete < used && w.count < BLOCK_ROWS) {
            size_t partial = used - complete;
            if (eof || partial != 1 || w.data[complete] != '@') {
                literal(w.data + complete, partial);
                continued = !eof;
                complete = used;
            }
        }
        used -= complete;
        memmove(w.data, w.data + complete, used);
        scanned = 0;
        w.count = 0;
        if (fflush(stdout) && !closed_pipe) return 2;
        if (eof && !used) break;
    }
    return ferror(stdout) && !closed_pipe ? 2 : 0;
}

static int unpack_blocks(FILE *in, unsigned wanted) {
    struct block_window w = {0};
    if (!wanted || wanted > BLOCK_ROWS) return 2;
    /* A literal may contain one extra escape byte. Oversize or incomplete
     * frames must fail before they expand past the encoder's limits. */
    char row[BLOCK_BYTES + 1];
    while (w.count < wanted) {
        size_t n = line_piece(in, row, sizeof(row), getc_unlocked(in));
        if (!n || row[n - 1] != '\n') return 2;
        size_t here = w.ends[w.count];
        const char *src = row;
        if (n >= 3 && !memcmp(row, "@@+", 3)) {
            size_t at = 3;
            unsigned line = number(row, n, &at), copies = 1;
            if (at < n && row[at] == '*') {
                ++at;
                copies = number(row, n, &at);
            }
            if (at != n - 1 || !line || line > w.count || !copies || copies > wanted - w.count)
                return 2;
            size_t from = w.ends[line - 1], bytes = w.ends[line] - from;
            if (copies > (BLOCK_BYTES - here) / bytes) return 2;
            for (unsigned i = 0; i < copies; ++i) {
                memcpy(w.data + here, w.data + from, bytes);
                here += bytes;
                w.ends[++w.count] = here;
            }
            write_bytes(w.data + here - bytes * copies, bytes * copies);
            continue;
        }
        if (n >= 3 && !memcmp(row, "@@=", 3)) {
            size_t at = 3;
            unsigned start = number(row, n, &at), count = 0;
            if (start && at < n && row[at++] == '+') count = number(row, n, &at);
            if (!count || at != n - 1 || start > w.count || count > w.count - (start - 1) ||
                count > wanted - w.count) return 2;
            size_t source = start - 1, len = w.ends[source + count] - w.ends[source];
            if (len > BLOCK_BYTES - here) return 2;
            memcpy(w.data + here, w.data + w.ends[source], len);
            for (size_t i = 0; i < count; ++i)
                w.ends[++w.count] = here + w.ends[source + i + 1] - w.ends[source];
            write_bytes(w.data + here, len);
            continue;
        }
        if (n >= 2 && !memcmp(row, "@@", 2)) {
            if (n < 3 || row[2] != '@') return 2;
            ++src;
            --n;
        }
        if (n > BLOCK_BYTES - here) return 2;
        memcpy(w.data + here, src, n);
        w.ends[++w.count] = here + n;
        write_bytes(src, n);
    }
    return 0;
}
