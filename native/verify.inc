/* The tail forms of 53 can run without starting the portable CLI. Keep only a
 * bounded tail, one candidate diagnostic and an anonymous compressed spool. */
struct verify_check {
    int fd;
    struct gzip_writer gzip;
    struct edge_rows *edges;
    bool failed, clipped, found, compiled, pending, paired, explicit_tail;
    regex_t location;
    char tail[4097], line[4097], header[4097], reason[4097];
    size_t kept, used, first_detail;
};

static void verify_uncolor(char *row) {
    char *dest = row;
    while (*row) {
        if (row[0] == '\033' && row[1] == '[') {
            char *end = row + 2 + strspn(row + 2, "0123456789;");
            if (*end == 'm' || *end == 'K') {
                row = end + 1;
                continue;
            }
        }
        *dest++ = *row++;
    }
    *dest = 0;
}

/* Skip -Werror, test_errors.py and "0 errors" before the slower regex. Every
 * SOURCE_ERROR branch needs one of these after the word, or a color code. */
static bool verify_error_hint(const char *data, size_t n) {
    const char *end = data + n;
    while ((data = memmem(data, (size_t)(end - data), "rror", 4))) {
        data += 4;
        if (data == end || memchr(":[\r\n\033", *data, 5)) return true;
        if (*data == ' ' && end - data > 1 && (data[1] == '\033' || isalpha((unsigned char)data[1]))) return true;
    }
    return false;
}

static bool verify_hint(const char *data, size_t n) {
    /* Match both error and Error. Test progress often mentions every .py
     * file, and ordinary Go logs commonly have a line but no column. */
    if (verify_error_hint(data, n) || (memchr(data, 'E', n) && memmem(data, n, "Exception", 9))) return true;
    if (memmem(data, n, "FAIL:", 5) || memmem(data, n, "ERROR:", 6)) return true;
    if (memmem(data, n, "defin", 5)) return true;  /* GNU ld: undefined or multiple definition */
    if (memmem(data, n, "find -l", 7)) return true;  /* GNU ld: cannot find -lNAME */
    if (memmem(data, n, ": Failure", 9)) return true;
    if (!memchr(data, '.', n)) return false;
    const char *end = data + n;
    bool colored = memchr(data, '\033', n) != NULL;
    while ((data = memmem(data, (size_t)(end - data), ".go", 3))) {
        if (colored) return true;
        data += 3;
        if (data == end) break;
        if (*data != ':') continue;
        ++data;
        while (data < end && isdigit((unsigned char)*data)) ++data;
        if (end - data >= 2 && *data == ':' && isdigit((unsigned char)data[1])) return true;
    }
    return false;
}

static bool verify_diagnostic(struct verify_check *s) {
    bool previous = s->pending;
    s->pending = false;
    if ((!previous && !verify_hint(s->line, s->used)) || memchr(s->line, 0, s->used)) return s->paired;
    while (s->used && s->line[s->used - 1] == '\r') --s->used;
    s->line[s->used] = 0;
    verify_uncolor(s->line);
    if (!s->compiled) {
        if (regcomp(&s->location, SOURCE_ERROR, REG_EXTENDED)) return false;
        s->compiled = true;
    }
    bool cmake = previous && !strncmp(s->header, "CMake ", 6);
    bool detail = cmake && !strncmp(s->line, "  ", 2) && s->line[strspn(s->line, " \t")];
    if (s->first_detail && !detail) return true;
    regmatch_t m;
    if (!detail && regexec(&s->location, s->line, 1, &m, 0)) return false;
    const unsigned char *p = (const unsigned char *)s->line;
    while (*p) {
        unsigned c = path_point(&p);
        if (c != '\t' && !py_printable_point(c)) return s->paired;
    }
    if (detail) {
        /* CMake wraps even a single missing filename over multiple lines.
         * Keep the first indented paragraph and match its first row in the tail. */
        if (!s->first_detail) {
            strcpy(s->reason, s->line);
            s->first_detail = strlen(s->line);
        } else {
            const char *text = s->line + strspn(s->line, " \t");
            size_t n = strlen(s->reason);
            if (n + 1 + strlen(text) >= sizeof(s->reason)) return true;
            s->reason[n] = ' ';
            strcpy(s->reason + n + 1, text);
        }
        s->paired = true;
        s->pending = true;
        return false;
    }
    /* unittest headings and bare ld errors start at column zero and stand alone. */
    if (!strncmp(s->line, "FAIL: ", 6) || !strncmp(s->line, "ERROR: ", 7)) return true;
    if (m.rm_so || !strncmp(s->line + strspn(s->line, "/\\-"), "ld", 2)) return true;
    /* Rust follows the error with a location, CMake does the reverse. */
    if (!strncmp(s->line, "error", 5) || !strncmp(s->line, "CMake ", 6)) {
        strcpy(s->header, s->line);
        s->pending = true;
    } else if (previous && !cmake && !strncmp(s->line + strspn(s->line, " "), "--> ", 4)) {
        s->paired = true;
    }
    return s->paired;
}

static void verify_chunk(void *context, const char *data, size_t size) {
    struct verify_check *s = context;
    if (!s->failed && !write_block(&s->gzip, s->fd, data, size)) s->failed = true;
    if (s->edges) {
        edge_feed(s->edges, data, size);
        return;
    }
    size_t take = size < 4096 ? size : 4096;
    size_t keep = s->kept < 4096 - take ? s->kept : 4096 - take;
    if (keep < s->kept || take < size) s->clipped = true;
    memmove(s->tail, s->tail + s->kept - keep, keep);
    memcpy(s->tail + keep, data + size - take, take);
    s->kept = keep + take;
    if (s->explicit_tail) return;

    /* Finish any split line. Skip whole runs of ordinary progress output. */
    bool check_block = true;
    while (size && !s->found) {
        if (!s->used && check_block) {
            if (!s->pending && !verify_hint(data, size)) {
                const char *last = memrchr(data, '\n', size);
                if (last) {
                    size -= (size_t)(last + 1 - data);
                    data = last + 1;
                }
            }
            check_block = false;
        }
        const char *end = memchr(data, '\n', size);
        size_t n = end ? (size_t)(end - data) : size;
        size_t count = n < 4096 - s->used ? n : 4096 - s->used;
        memcpy(s->line + s->used, data, count);
        s->used += count;
        if (!end) break;
        if (s->pending || s->used >= 5) s->found = verify_diagnostic(s);
        s->used = 0;
        size -= n + 1;
        data = end + 1;
    }
}

/* Match decode('utf-8', 'replace').splitlines(), including partial sequences
 * at either edge of the 4096-byte window and embedded NULs. */
static void verify_preview(struct verify_check *s, struct output *out, long limit) {
    char rows[4096 * 3 + 1], *end = rows;
    const unsigned char *p = (const unsigned char *)s->tail, *stop = p + s->kept;
    while (p < stop) {
        const unsigned char *start = p;
        unsigned c = path_point(&p);
        if (c >= 0xdc80 && c <= 0xdcff) {
            p = replacement_end(start);
            memcpy(end, "\xef\xbf\xbd", 3);
            end += 3;
        } else if ((c >= 10 && c <= 13) || (c >= 28 && c <= 30) || c == 0x85 || c == 0x2028 || c == 0x2029) {
            if (c == '\r' && *p == '\n') ++p;
            *end++ = '\n';
        } else {
            memcpy(end, start, (size_t)(p - start));
            end += p - start;
        }
    }
    if (end > rows && end[-1] != '\n') *end++ = '\n';
    char *first = end;
    bool next_is_location = false;
    for (long i = 0; i < limit && first > rows; ++i) {
        char *lf = memrchr(rows, '\n', (size_t)(first - rows - 1));
        char *row = lf ? lf + 1 : rows;
        if (s->found) {
            size_t length = (size_t)(first - row - 1);
            char visible[4097] = "";
            if (length < sizeof(visible) && !memchr(row, 0, length)) {
                memcpy(visible, row, length);
                visible[length] = 0;
                verify_uncolor(visible);
            }
            if (s->paired) {
                if (next_is_location && !strcmp(s->header, visible)) s->found = false;
                next_is_location = s->first_detail ?
                    strlen(visible) == s->first_detail && !memcmp(s->reason, visible, s->first_detail) :
                    !strcmp(s->line, visible);
            } else if (!strcmp(s->line, visible)) s->found = false;
        }
        first = row;
    }
    if (s->clipped || first > rows) {
        if (s->found) {
            char joined[sizeof(s->header) + sizeof(s->line) + 1];
            const char *diagnostic = s->line;
            if (s->paired) {
                if (s->first_detail)
                    snprintf(joined, sizeof(joined), "%s %s", s->header, s->reason + strspn(s->reason, " \t"));
                else
                    snprintf(joined, sizeof(joined), "%s: %s", strstr(s->line, "--> ") + 4, s->header);
                diagnostic = joined;
            }
            const unsigned char *cursor = (const unsigned char *)diagnostic;
            for (int i = 0; *cursor && i < 240; ++i) path_point(&cursor);
            append_bytes(out, diagnostic, (size_t)((const char *)cursor - diagnostic));
            append(out, "%s\n", *cursor ? "…" : "");
        }
        append(out, "...\n");
    }
    append_bytes(out, first, (size_t)(end - first));
}

static bool verify_save(int spool, struct output *out) {
    struct render_file file = {0};
    if (lseek(spool, 0, SEEK_SET) < 0 || !render_open(&file, true)) return false;
    char buffer[65536];
    ssize_t n;
    for (;;) {
        n = read(spool, buffer, sizeof(buffer));
        if (n < 0 && errno == EINTR) continue;
        if (n <= 0 || !capture_block(file.fd, buffer, (size_t)n)) break;
    }
    bool ok = !close(file.fd) && !n;
    if (!ok) unlinkat(file.dir, file.name, 0);
    else {
        if (file.days) render_expire(file.dir, file.days);
        append(out, "%s/%s\n", file.directory, file.name);
    }
    close(file.dir);
    return ok;
}

static const char *verify_count(int argc, char **argv, int *index, char flag, const char *name, bool *keep) {
    const char *arg = argv[*index];
    const char *joined = flag == 'e' ? "-ke" : "-kn";
    if (strncmp(arg, joined, 3)) return numeric_option(argc, argv, index, flag, name);
    *keep = true;
    return arg[3] && arg[3] != '=' ? arg + 3 : numeric_option(argc, argv, index, 0, joined);
}

/* Return -1 for an ambiguous run, 0 for a filter matching nothing. */
static long verify_ctest_count(const char *program, struct verify_check *s) {
    const char *slash = strrchr(program, '/');
    const char *name = slash ? slash + 1 : program;
    if (strcmp(name, "ctest") && strcmp(name, "ctest.exe")) return -1;
    if (s->clipped || memchr(s->tail, 0, s->kept)) return -1;
    s->tail[s->kept] = 0;
    verify_uncolor(s->tail);
    size_t n = strlen(s->tail);
    while (n && (s->tail[n - 1] == '\n' || s->tail[n - 1] == '\r')) --n;
    const char *lf = memrchr(s->tail, '\n', n);
    const char *line = lf ? lf + 1 : s->tail;
    size_t prefix = (size_t)(line - s->tail);
    if (memmem(s->tail, prefix, "No tests were found!!!", sizeof("No tests were found!!!") - 1) ||
        memmem(s->tail, prefix, "Total Tests: 0", sizeof("Total Tests: 0") - 1)) return -1;
    n -= prefix;
    bool empty = (n == sizeof("No tests were found!!!") - 1 && !memcmp(line, "No tests were found!!!", n)) ||
                 (n == sizeof("Total Tests: 0") - 1 && !memcmp(line, "Total Tests: 0", n));
    const char *marker = strstr(s->tail, "% tests passed");
    if (marker && (empty || strstr(marker + 1, "% tests passed"))) return -1;
    regex_t re;
    regmatch_t m[5];
    long total = 0;
    if (!empty) {
        if (regcomp(&re, CTEST_SUMMARY, REG_EXTENDED)) return -1;
        int rc = regexec(&re, s->tail, COUNT(m), m, 0);
        regfree(&re);
        if (rc) return -1;
        total = strtol(s->tail + m[4].rm_so, NULL, 10);
    }
    /* CTest can report 100% even with skipped tests. Require all the passing rows. */
    if (regcomp(&re, CTEST_RESULT, REG_EXTENDED | REG_NEWLINE)) return -1;
    long seen = 0;
    const char *p = s->tail;
    while (!regexec(&re, p, COUNT(m), m, 0)) {
        if (m[3].rm_so < 0 || strtol(p + m[1].rm_so, NULL, 10) != ++seen ||
            strtol(p + m[2].rm_so, NULL, 10) != total) {
            seen = -1;
            break;
        }
        p += m[0].rm_eo;
    }
    regfree(&re);
    return seen == total ? total : -1;
}

static bool verify_empty_gtest(const struct verify_check *s) {
    static const char hint[] = "0 tests from 0 test suites ran.";
    if (s->clipped || memchr(s->tail, 0, s->kept) ||
        !memmem(s->tail, s->kept, hint, sizeof(hint) - 1)) return false;
    char text[sizeof(s->tail)];
    memcpy(text, s->tail, s->kept);
    text[s->kept] = 0;
    verify_uncolor(text);
    const char *passed = strstr(text, "[  PASSED  ]");
    if (!passed || strstr(passed + 1, "[  PASSED  ]")) return false;
    regex_t summary;
    if (regcomp(&summary, EMPTY_GTEST, REG_EXTENDED | REG_NOSUB)) return false;
    bool empty = !regexec(&summary, text, 0, NULL, 0);
    regfree(&summary);
    return empty;
}

static bool verify_assignment(const char *arg) {
    const char *eq = strchr(arg, '=');
    if (!eq || eq == arg || isdigit((unsigned char)*arg)) return false;
    for (; arg < eq; ++arg)
        if (*arg != '_' && ((unsigned char)*arg > 127 || !isalnum((unsigned char)*arg))) return false;
    return true;
}

/* Look through env assignments only when interpreting the finished check. */
static char **verify_test_command(char **argv) {
    const char *slash = strrchr(*argv, '/');
    if (strcmp(slash ? slash + 1 : *argv, "env")) return argv;
    char **cmd = argv + 1;
    while (*cmd && verify_assignment(*cmd)) ++cmd;
    return *cmd ? cmd : argv;
}

static bool verify_python_name(const char *name) {
    if (strncmp(name, "python", 6)) return false;
    const char *version = name + 6;
    const char *suffix = version + strspn(version, "0123456789.");
    if (!isdigit((unsigned char)*version)) return !*version;
    if (*suffix == 't') ++suffix;
    if (*suffix == 'd') ++suffix;
    return !*suffix;
}

/* The default success view can reuse the tail after the log has been written. */
static const char *verify_python_summary(char **argv, struct verify_check *s) {
    const char *slash = strrchr(*argv, '/');
    const char *name = slash ? slash + 1 : *argv;
    bool unit = false;
    if (verify_python_name(name)) {
        /* Only interpreter flags that take no argument. Never scan past a script or -c. */
        ++argv;
        while (*argv && (*argv)[0] == '-' && (*argv)[1] &&
               !(*argv)[1 + strspn(*argv + 1, "bBdEIOPqRsSuv")]) ++argv;
        if (!*argv || strcmp(*argv, "-m") || !argv[1]) return NULL;
        unit = !strcmp(argv[1], "unittest");
        if (!unit && strcmp(argv[1], "pytest")) return NULL;
    } else if (strcmp(name, "pytest") && strcmp(name, "py.test")) return NULL;
    if (!s->kept || memchr(s->tail, 0, s->kept)) return NULL;
    s->tail[s->kept] = 0;
    verify_uncolor(s->tail);
    size_t n = strlen(s->tail);
    if (n && s->tail[n - 1] == '\n') --n;
    if (n && s->tail[n - 1] == '\r') --n;
    const char *pattern = n && s->tail[n - 1] == '=' ? PYTEST_FOOTER : PYTEST_SUMMARY;
    if (unit) pattern = UNITTEST_SUMMARY;
    regex_t summary;
    if (regcomp(&summary, pattern, REG_EXTENDED)) return NULL;
    regmatch_t m[5];
    int rc = regexec(&summary, s->tail, COUNT(m), m, 0);
    regfree(&summary);
    if (rc || (!m[1].rm_eo && s->clipped)) return NULL;
    size_t end = m[2].rm_eo;
    if (unit && m[4].rm_so >= 0) {
        size_t len = m[4].rm_eo - m[4].rm_so;
        memcpy(s->tail + end, ", ", 2);
        memmove(s->tail + end + 2, s->tail + m[4].rm_so, len);
        end += len + 2;
    }
    if (end - m[2].rm_so > 160) return NULL;
    s->tail[end] = 0;
    return s->tail + m[2].rm_so;
}

static int verify_run(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (json || !argc) return DEFER;
    bool keep = false, literal = false;
    long tail = -1, edges = 0;
    int i = 0;
    /* Everything after the first operand belongs to the child, even --json. */
    for (; i < argc && argv[i][0] == '-'; ++i) {
        const char *arg = argv[i];
        if (!strcmp(arg, "--")) { literal = true; ++i; break; }
        if (!strcmp(arg, "-k") || !strcmp(arg, "--keep")) {
            keep = true;
            continue;
        }
        if (edges) return DEFER;
        bool keep_peek = !strcmp(arg, "-kp") || !strcmp(arg, "-pk");
        if (keep_peek || !strcmp(arg, "-p") || !strcmp(arg, "--peek")) {
            keep |= keep_peek;
            edges = 3;
            continue;
        }
        const char *value = verify_count(argc, argv, &i, 'e', "--edges", &keep);
        if (value) {
            if (!positive(value, &edges) || edges > EDGE_LINES / 2) return DEFER;
            continue;
        }
        value = verify_count(argc, argv, &i, 'n', "--tail", &keep);
        if (!value) return DEFER;
        if (!strcmp(value, "0")) tail = 0;
        else if (!positive(value, &tail)) return DEFER;
    }
    if (i == argc || (edges && tail >= 0)) return DEFER;
    argv += i;
    size_t assignments = 0;
    while (!literal && argv[assignments] && verify_assignment(argv[assignments])) ++assignments;
    const char *program = argv[assignments];
    if (!program) {
        fputs("cops: provide a command to verify\n", stderr);
        return 2;
    }
    const char *state = getenv("XDG_STATE_HOME");
    if (!state) state = getenv("HOME");
    if (!state || *state != '/' || strlen(state) > PATH_MAX - 80 || !valid_utf8(state)) return DEFER;
    int in = capture_fd(open("/dev/null", O_RDONLY | O_CLOEXEC));
    if (in < 0) return DEFER;
    struct verify_check s = {.fd = capture_file(), .gzip.enabled = true, .explicit_tail = tail >= 0};
    struct edge_rows view;
    if (edges) {
        view.head = view.tail = edges;
        view.width = EDGE_WIDTH;
        view.used = view.total = 0;
        s.edges = &view;
    }
    if (s.fd < 0 || !gzip_begin(&s.gzip, s.fd)) {
        if (s.fd >= 0) close(s.fd);
        close(in);
        return DEFER;
    }
    /* Never hand off a command after it may have started, even if saving or
     * rendering its output fails. Both child streams share the same pipe. */
    out->no_retry = true;
    out->capacity = 16384;
    struct capture_sink sink = {.context = &s, .out = verify_chunk, .merged = true, .assignments = assignments};
    struct capture c;
    int rc = capture_argv_input((const char *const *)argv, NULL, false, -1, in, &sink, &c);
    close(in);
    if (!s.found && s.used) s.found = verify_diagnostic(&s);
    if (s.first_detail) s.found = true;
    if (s.compiled) regfree(&s.location);
    bool ok = gzip_finish(&s.gzip) && !s.failed;
    int status = c.status < 0 ? 128 - c.status : c.status;
    if (rc) {
        fprintf(stderr, "cops: cannot run or capture %s\n", program);
        status = rc == DEFER ? 2 : rc;
    } else if (ok) {
        char **test = !status && tail < 0 && !edges ? verify_test_command(argv + assignments) : NULL;
        const char *counts = test ? verify_python_summary(test, &s) : NULL;
        long ctest = test ? verify_ctest_count(*test, &s) : -1;
        if (status) append(out, "exit %d\n", status);
        else if (counts) append(out, "ok (%s)\n", counts);
        else if (ctest > 0) append(out, "ok (%ld passed)\n", ctest);
        else if (test && (ctest == 0 || verify_empty_gtest(&s)))
            append(out, "ok (0 tests)\n");
        else append(out, "ok\n");
        if (tail < 0) tail = status ? 8 : 0;
        if (edges) keep |= edge_print(&view, out, true);
        else if (s.kept && tail) verify_preview(&s, out, tail);
        if (keep || (status && (edges ? view.total : s.kept))) ok = verify_save(s.fd, out);
    }
    close(s.fd);
    if (!ok) {
        if (!status) out->size = 0;  /* Don't print "ok" if -k failed. */
        fputs("cops: cannot save check output\n", stderr);
        return 2;
    }
    return status;
}
