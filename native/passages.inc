/* Search paragraphs in source order. Keep the requested page in memory
 * and spool large saves until the final match count is known. */
struct passage_query {
    const char *terms[32], *files[32];
    size_t nt, nf;
    bool memory, locations, paged;
    long skip, limit, chars, total, shown;
    const char *dest;
    struct local_save *save;
    struct output *full, *record;
};

static bool passage_options(struct passage_query *q, int argc, char **argv, char *words, struct output *out) {
    struct output query_text = {0};
    bool closed = false, operands = false;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i], *value;
        if (operands || *arg != '-' || !arg[1]) {
            if (closed || !ascii(arg)) return false;
            if (query_text.size) append_bytes(&query_text, " ", 1);
            append_bytes(&query_text, arg, strlen(arg));
            if (!*arg || query_text.overflow) return false;
            continue;
        }
        if (!strcmp(arg, "--")) {
            operands = true;
            continue;
        }
        if (query_text.size) closed = true;
        char flag;
        if (arg[1] != '-') {
            const char *s = arg + 1;
            while (*s == 'l' || *s == 'm') {
                if (*s++ == 'l') q->locations = true;
                else q->memory = true;
            }
            if (!*s) continue;
            flag = *s++;
            if (*s) value = s + (*s == '=');
            else if (++i < argc) value = argv[i];
            else return false;
        } else if (!strcmp(arg, "--memory")) { q->memory = true; continue; }
        else if (!strcmp(arg, "--locations")) { q->locations = true; continue; }
        else if (!strcmp(arg, "--json")) { out->json = true; continue; }
        else if ((value = numeric_option(argc, argv, &i, 0, "--limit"))) flag = 'n';
        else if ((value = numeric_option(argc, argv, &i, 0, "--chars"))) flag = 'c';
        else if ((value = numeric_option(argc, argv, &i, 0, "--skip"))) flag = 's';
        else if ((value = numeric_option(argc, argv, &i, 0, "--file"))) flag = 'f';
        else return false;
        if (flag == 'n' || flag == 'c') {
            if (!positive(value, flag == 'n' ? &q->limit : &q->chars)) return false;
        } else if (flag == 's') {
            if (!context_size(value, &q->skip)) return false;
            q->paged = true;
        } else if (flag == 'f') {
            if (!simple_path(value) || q->nf == COUNT(q->files) - 1) return false;
            size_t j = 0;
            while (j < q->nf && strcmp(q->files[j], value)) ++j;
            if (j == q->nf) q->files[q->nf++] = value;
        } else return false;
    }
    if (!query_text.size) return false;
    if (q->save) {
        struct output *header = &q->save->buffer;
        append(header, "{\n  \"query\": ");
        write_json_string(header, query_text.bytes);
        append(header, ",\n  \"searched\": [");
    }
    if (out->json) {
        append(out, "{\"query\":");
        write_json_string(out, query_text.bytes);
        append(out, ",\"searched\":[");
    }
    memcpy(words, query_text.bytes, query_text.size + 1);
    char *save;
    const char *spaces = " \t\r\n\v\f\x1c\x1d\x1e\x1f";
    for (char *term = strtok_r(words, spaces, &save); term; term = strtok_r(NULL, spaces, &save)) {
        if (q->nt == COUNT(q->terms)) return false;
        q->terms[q->nt++] = term;
    }
    return q->nt != 0;
}

/* Python reads the notes directory and its named notes. The native path
 * searches explicitly named files and the optional memory file. */
static bool passage_paths(struct passage_query *q, char *memory) {
    const char *home = getenv("HOME"), *codex = getenv("CODEX_HOME");
    if (!q->nf) return false;
    if (q->memory) {
        if (!codex && (!home || *home != '/' || !home[1] || !simple_path(home))) return false;
        if (codex && (!simple_path(codex) || !strcmp(codex, "/"))) return false;
        int n = snprintf(memory, PATH_MAX, "%s%s/memories/MEMORY.md", codex ? codex : home, codex ? "" : "/.codex");
        if (n < 0 || n >= PATH_MAX) return false;
        for (size_t i = 0; i < q->nf; ++i)
            if (!strcmp(memory, q->files[i])) return false;
        q->files[q->nf++] = memory;
    }
    return true;
}

/* ASCII searches agree with Python casefold except where a non-ASCII
 * character folds into ASCII. Defer those and Unicode paragraph separators. */
static bool passage_simple(const char *text) {
    const unsigned char *p = (const unsigned char *)text;
    while (*p) {
        if (*p < 128) {
            ++p;
            continue;
        }
        unsigned c = path_point(&p);
        if (c >= 0xdc80 && c <= 0xdcff) return false;
        if (c > passage_special[COUNT(passage_special) - 1]) continue;
        size_t lo = 0, hi = COUNT(passage_special);
        while (lo < hi) {
            size_t i = (lo + hi) / 2;
            if (passage_special[i] == c) return false;
            if (passage_special[i] < c) lo = i + 1;
            else hi = i;
        }
    }
    return true;
}

static char *passage_advance(char *s, size_t chars) {
    while (*s && chars--) {
        ++s;
        while ((*s & 0xc0) == 0x80) ++s;
    }
    return s;
}

static void passage_match(struct passage_query *q, char *text, const char *path, long line,
                          long last, bool *listed, struct output *rows) {
    char *first = NULL;
    for (size_t i = 0; i < q->nt; ++i) {
        char *hit = strcasestr(text, q->terms[i]);
        if (!hit) return;
        if (!first || hit < first) first = hit;
    }
    if (q->full) {
        struct output *full = q->full;
        if (q->total) append_bytes(full, ",", 1);
        append_bytes(full, output_text(q->record), q->record->size);
        append(full, "%ld,\n      \"text\": ", line);
        write_json_string(full, text);
        append_bytes(full, "\n    }", 6);
        if (full->overflow || !spool_json(full)) {
            rows->overflow = true;
            return;
        }
    }
    if (++q->total <= q->skip || q->shown >= q->limit) return;
    if (rows->json) {
        if (q->shown) append(rows, ",");
        append(rows, "{\"file\":");
        write_json_string(rows, path);
    }
    ++q->shown;
    if (q->locations) {
        if (rows->json) append(rows, ",\"line\":%ld,\"last\":%ld}", line, last);
        else {
            if (*listed) append(rows, ",");
            else append(rows, "%s:", path);
            *listed = true;
            append(rows, "%ld", line);
            if (last != line) append(rows, "-%ld", last);
        }
        return;
    }
    size_t chars = (size_t)q->chars;
    char *start = text;
    if (render_chars(text) > chars) {
        char c = *first;
        *first = 0;
        size_t pos = render_chars(text);
        *first = c;
        if (pos > chars / 4) start = passage_advance(text, pos - chars / 4);
        line += (long)block_newlines(text, (size_t)(start - text));
    }
    char *end = passage_advance(start, chars);
    bool truncated = start != text || *end;
    *end = 0;
    if (rows->json) {
        append(rows, ",\"line\":%ld,\"text\":", line);
        write_json_string(rows, start);
        append(rows, ",\"truncated\":%s}", truncated ? "true" : "false");
    } else append(rows, "%s:%ld\n%s%s\n", path, line, start, truncated ? "\n[excerpt truncated]" : "");
}

/* A span contains complete nonblank lines. Normalize CRLF in place before
 * searching. As elsewhere, bare internal CR needs Python's universal reader. */
static bool passage_prepare(char *s, size_t n) {
    if (n && s[n - 1] == '\n') --n;
    if (n && s[n - 1] == '\r') --n;
    s[n] = 0;
    if (memchr(s, 0, n) || (!ascii_bytes(s, n) && !passage_simple(s))) return false;
    char *cr = memchr(s, '\r', n);
    if (cr) {
        char *dst = cr;
        for (; *cr; ++cr) {
            if (*cr != '\r') *dst++ = *cr;
            else if (cr[1] != '\n') return false;
        }
        *dst = 0;
    }
    return true;
}

static bool passage_file(struct passage_query *q, const char *path, struct output *rows) {
    FILE *stream = open_regular(path);
    if (!stream) return false;
    if (q->save) {
        /* Encode the shared part of each record once per source. */
        q->record->size = 0;
        append(q->record, "\n    {\n      \"file\": ");
        write_json_string(q->record, path);
        append(q->record, ",\n      \"line\": ");
        if (q->record->overflow || !save_begin(q->save, q->dest, fileno(stream))) {
            fclose(stream);
            return false;
        }
    }
    OUTPUT_BUFFER(block);
    size_t scan = 0;
    long number = 0, start = 1;
    bool listed = false, ok = false, plain = true;
    /* Keep only the unfinished paragraph, with a cursor for partial lines. */
    while (!rows->overflow) {
        size_t chunk = number || block.size ? 32768 : sizeof(block.bytes) - 1;
        char *buf = output_space(&block, chunk);
        if (!buf) break;
        size_t checked = block.size;
        block.size += fread(buf + block.size, 1, chunk, stream);
        if (ferror(stream)) break;
        buf[block.size] = 0;
        size_t fresh = block.size - checked;
        bool ascii = !memchr(buf + checked, 0, fresh) && !memchr(buf + checked, '\r', fresh)
                     && ascii_bytes(buf + checked, fresh);
        plain = plain && ascii;
        size_t first = 0;
        while (scan < block.size) {
            char *line = buf + scan;
            char *nl = memchr(buf + checked, '\n', block.size - checked);
            if (!nl && !feof(stream)) break;
            size_t end = nl ? (size_t)(nl - buf) : block.size;
            size_t n = end - scan;
            if (n && line[n - 1] == '\r') --n;
            if (!n || ((unsigned char)*line <= ' ' && strspn(line, " \t\v\f\x1c\x1d\x1e\x1f") == n)) {
                if (scan != first) {
                    if (plain) buf[scan - 1] = 0;
                    else if (!passage_prepare(buf + first, scan - first)) goto done;
                    passage_match(q, buf + first, path, start, number, &listed, rows);
                }
                plain = ascii;
                first = end + !!nl;
                start = number + 2;
            }
            ++number;
            checked = scan = end + !!nl;
        }
        if (feof(stream)) {
            if (scan != first) {
                if (!passage_prepare(buf + first, scan - first)) break;
                passage_match(q, buf + first, path, start, number, &listed, rows);
            }
            ok = true;
            break;
        }
        if (first) {
            block.size -= first;
            scan -= first;
            memmove(buf, buf + first, block.size);
        }
    }
done:
    fclose(stream);
    if (listed) append(rows, "\n");
    return ok && !rows->overflow;
}

static int passage_search(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    const char *dest = save_tail(&argc, argv);
    if (dest)
        for (int i = 0; i < argc; ++i)
            if (!strcmp(argv[i], "--")) return DEFER;
    LOCAL_SAVE(saved, dest);
    OUTPUT_BUFFER(full);
    OUTPUT_BUFFER(record);
    struct passage_query q = {.limit = 5, .chars = 1200, .dest = dest,
                              .save = saved, .full = dest ? &full : NULL, .record = &record};
    char words[TEXT_LIMIT + 1], memory[PATH_MAX];
    out->capacity = 8192;
    out->json = json;
    if (!passage_options(&q, argc, argv, words, out) || !passage_paths(&q, memory)) return DEFER;
    OUTPUT_BUFFER(rows);
    rows.json = out->json;
    for (size_t i = 0; i < q.nf; ++i) {
        if (!passage_file(&q, q.files[i], &rows)) return DEFER;
        if (saved) {
            append(&saved->buffer, "%s\n    ", i ? "," : "");
            write_json_string(&saved->buffer, q.files[i]);
        }
        if (out->json) {
            if (i) append(out, ",");
            write_json_string(out, q.files[i]);
        }
    }
    if (out->json) append(out, "],\"matches_total\":%ld,\"matches\":[", q.total);
    append_bytes(out, output_text(&rows), rows.size);
    if (out->json) append(out, "]");
    else append(out, "%ld matching passages; showing %ld\n", q.total, q.shown);
    long next = q.skip + q.shown;
    if ((q.paged || q.locations) && next < q.total)
        append(out, out->json ? ",\"next\":%ld" : "+ -s %ld\n", next);
    if (out->json) append(out, "}\n");
    int status = q.shown ? 0 : 1;
    if (!saved || out->overflow) return status;
    append(&saved->buffer, "\n  ],\n  \"matches_total\": %ld,\n  \"matches\": [", q.total);
    if (!save_flush(saved)) return DEFER;
    if (full.spool && (fseeko(full.spool, 0, SEEK_SET) || !publish_spool(full.spool, saved->fd))) return DEFER;
    if (!capture_block(saved->fd, output_text(&full), full.size)) return DEFER;
    append(&saved->buffer, "%s]\n}\n", q.total ? "\n  " : "");
    return publish_projection(saved, out, status);
}
