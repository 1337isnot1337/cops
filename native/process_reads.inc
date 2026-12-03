enum { PROCESS_TABLE_LIMIT = 2 * 1024 * 1024, PROCESS_ROW_LIMIT = 32768 };
enum { PROCESS_TIMEOUT_MS = 30000 };

struct process_row {
    long pid, ppid, rss, cpu_whole;
    char cpu_tenth;
    char *state, *elapsed, *command;
    struct process_row *first_child, *last_child, *next_sibling;
    bool seen;
};

static bool process_space(unsigned char c) {
    return isspace(c) || (c >= 0x1c && c <= 0x1f);
}

static char *process_skip_space(char *s) {
    while (process_space((unsigned char)*s)) ++s;
    return s;
}

static char *process_trim(char *s) {
    char *start = process_skip_space(s);
    char *end = start + strlen(start);
    while (end > start && process_space((unsigned char)end[-1])) --end;
    *end = 0;
    return start;
}

static bool process_split_safe(const char *text) {
    const unsigned char *p = (const unsigned char *)text;
    while (*p) {
        unsigned point = path_point(&p);
        if ((point >= 0x0b && point <= 0x0d) || (point >= 0x1c && point <= 0x1f) ||
            point == 0x85 || point == 0xa0 || point == 0x1680 || (point >= 0x2000 && point <= 0x200a) ||
            point == 0x2028 || point == 0x2029 || point == 0x202f || point == 0x205f || point == 0x3000)
            return false;
    }
    return true;
}

static unsigned process_fields(char **line, char **fields, unsigned count) {
    unsigned i = 0;
    while (i < count) {
        char *s = process_skip_space(*line);
        if (!*s) break;
        fields[i++] = s;
        while (*s && !process_space((unsigned char)*s)) ++s;
        if (*s) *s++ = 0;
        *line = s;
    }
    return i;
}

static bool process_number(const char *s, long *number) {
    if (!*s || s[strspn(s, "0123456789")]) return false;
    errno = 0;
    *number = strtol(s, NULL, 10);
    return !errno;
}

static bool process_stats(struct process_row *row, const char *cpu, const char *rss) {
    char whole[12];
    size_t n = strspn(cpu, "0123456789");
    if (!n || n >= sizeof(whole) || (cpu[n] && (cpu[n] != '.' ||
        !isdigit((unsigned char)cpu[n + 1]) || cpu[n + 2]))) return false;
    memcpy(whole, cpu, n);
    whole[n] = 0;
    row->cpu_tenth = cpu[n] ? cpu[n + 1] : '0';
    return process_number(whole, &row->cpu_whole) && process_number(rss, &row->rss);
}

static char *process_captured(int fd, size_t limit) {
    struct stat st;
    if (fstat(fd, &st) || st.st_size < 0 || (uintmax_t)st.st_size > limit) return NULL;
    size_t size = (size_t)st.st_size;
    char *data = malloc(size + 1);
    if (!data) return NULL;
    if (pread(fd, data, size, 0) != (ssize_t)size || memchr(data, 0, size)) {
        free(data);
        return NULL;
    }
    data[size] = 0;
    if (!valid_utf8(data)) {
        free(data);
        return NULL;
    }
    return data;
}

enum process_query { PROCESS_USAGE, PROCESS_HEALTH, PROCESS_TREE };

static int process_ps(const char *pid, enum process_query query, int64_t deadline, char **text) {
    const char *const usage[] = {"ps", "-p", pid, "-o", "etime=,pcpu=,rss=", NULL};
    const char *const health[] = {"ps", "-p", pid, "-o", "pid=,stat=,etime=,pcpu=,rss=", NULL};
    const char *const tree[] = {"ps", "-e", "-o", "pid=,ppid=,stat=,etime=,pcpu=,rss=,args=", NULL};
    const char *const *cmd = query == PROCESS_USAGE ? usage : query == PROCESS_HEALTH ? health : tree;
    int64_t remaining = deadline - clock_ms();
    if (remaining <= 0) return capture_timeout(cmd, 0);
    /* Match the reference ps locale and restore it before any fallback. */
    const char *locale = getenv("LC_ALL");
    char *saved = locale ? strdup(locale) : NULL;
    if ((locale && !saved) || setenv("LC_ALL", "C", 1)) {
        free(saved);
        return DEFER;
    }
    struct capture cap;
    int rc = capture_argv(cmd, NULL, false, (int)remaining, &cap);
    int restored = saved ? setenv("LC_ALL", saved, 1) : unsetenv("LC_ALL");
    free(saved);
    if (restored) {
        if (!rc) capture_close(&cap);
        return DEFER;
    }
    if (rc) return rc == 124 ? capture_timeout(cmd, (int)((remaining + 999) / 1000)) : rc;
    if (!cap.status) {
        *text = process_captured(cap.out_fd, PROCESS_TABLE_LIMIT);
        rc = *text ? 0 : DEFER;
    } else {
        rc = DEFER;
        char *error = process_captured(cap.err_fd, 16384);
        if (error && ascii(error)) {
            char *message = process_trim(error);
            if (cap.status == 1 && query != PROCESS_TREE && !*message) {
                char *unused = process_captured(cap.out_fd, 16384);
                if (!unused) goto error_done;
                bool missing = !*process_trim(unused);
                free(unused);
                if (missing) {
                    rc = 1;
                    goto error_done;
                }
            }
            if (query == PROCESS_HEALTH)
                fprintf(stderr, "cops: ps: %.500s\n", message);
            else if (query == PROCESS_TREE)
                fprintf(stderr, "cops: ps -e -o: %.1200s\n", *message ? message : "command failed");
            else if (*message)
                fprintf(stderr, "cops: %.1200s\n", message);
            else
                fprintf(stderr, "cops: ps exited %d\n", cap.status);
            rc = 2;
        }
error_done:
        free(error);
    }
    capture_close(&cap);
    return rc;
}

static int process_usage_read(long pid, const char *operand, int64_t deadline, bool json, struct output *out) {
    char *text = NULL;
    int rc = process_ps(operand, PROCESS_USAGE, deadline, &text);
    if (rc == 1) {
        if (json) append(out, "{\"pid\":%ld,\"alive\":false}", pid);
        append(out, "\n");
    }
    if (rc) return rc;
    char *line = text, *fields[3];
    struct process_row row = {0};
    if (!process_split_safe(text) || process_fields(&line, fields, 3) != 3 || *process_skip_space(line) ||
        !process_stats(&row, fields[1], fields[2])) {
        free(text);
        return DEFER;
    }
    if (json) {
        append(out, "{\"pid\":%ld,\"alive\":true,\"elapsed\":", pid);
        write_json_string(out, fields[0]);
        append(out, ",\"cpu_percent\":%ld.%c,\"rss_kib\":%ld}\n", row.cpu_whole, row.cpu_tenth, row.rss);
    } else {
        append(out, "%s\t%s\t%s\n", fields[0], fields[1], fields[2]);
    }
    free(text);
    return 0;
}

static int process_compare(const void *a, const void *b) {
    long left = (*(struct process_row *const *)a)->pid;
    long right = (*(struct process_row *const *)b)->pid;
    return (left > right) - (left < right);
}

static struct process_row *process_find(struct process_row **index, size_t count, long pid) {
    struct process_row key = {.pid = pid}, *search = &key;
    struct process_row **match = bsearch(&search, index, count, sizeof(*index), process_compare);
    return match ? *match : NULL;
}

static bool process_table(char *text, struct process_row *rows, struct process_row **index, size_t *count) {
    char *next;
    for (char *line = strtok_r(text, "\n", &next); line; line = strtok_r(NULL, "\n", &next)) {
        char *fields[6];
        if (process_fields(&line, fields, 6) != 6) continue;
        struct process_row *row = rows + *count;
        if (!process_number(fields[0], &row->pid) || !process_number(fields[1], &row->ppid) ||
            !process_stats(row, fields[4], fields[5])) return false;
        row->state = fields[2];
        row->elapsed = fields[3];
        row->command = process_skip_space(line);
        index[(*count)++] = row;
    }
    qsort(index, *count, sizeof(*index), process_compare);
    for (size_t i = 1; i < *count; ++i)
        if (index[i-1]->pid == index[i]->pid) return false;
    return true;
}

static void process_member(struct output *out, bool compact, const char *key) {
    if (out->size && out->bytes[out->size - 1] != '{') append(out, compact ? "," : ", ");
    append(out, compact ? "\"%s\":" : "\"%s\": ", key);
}

static void process_row_json(struct output *out, const struct process_row *row, bool compact,
                             bool alive, bool tree, bool command) {
    append(out, "{");
    process_member(out, compact, "pid");
    append(out, "%ld", row->pid);
    if (tree) {
        process_member(out, compact, "ppid");
        append(out, "%ld", row->ppid);
        process_member(out, compact, "state");
        write_json_string(out, row->state);
    }
    process_member(out, compact, "alive");
    append(out, "%s", alive ? "true" : "false");
    if (row->state && !tree) {
        process_member(out, compact, "state");
        write_json_string(out, row->state);
    }
    if (row->state) {
        process_member(out, compact, "elapsed");
        write_json_string(out, row->elapsed);
        process_member(out, compact, "cpu_percent_avg");
        append(out, "%ld.%c", row->cpu_whole, row->cpu_tenth);
        process_member(out, compact, "rss_kib");
        append(out, "%ld", row->rss);
    }
    if (command) {
        char prefix[4 * 400 + 1];
        const unsigned char *s = (const unsigned char *)(row->command ? row->command : "");
        const unsigned char *end = s;
        for (unsigned i = 0; i < 400 && *end; ++i) path_point(&end);
        size_t n = (size_t)(end - s);
        memcpy(prefix, s, n);
        prefix[n] = 0;
        process_member(out, compact, "command");
        write_json_string(out, prefix);
    }
    append(out, "}");
}

/* json.dumps in the human-readable view escapes Unicode, including DEL. */
static void process_ascii_json(struct output *out, const char *text) {
    const unsigned char *p = (const unsigned char *)text;
    while (*p && !out->overflow) {
        unsigned point = path_point(&p);
        if (point < 127) {
            append(out, "%c", point);
        } else {
            if (point >= 0x10000) {
                point -= 0x10000;
                append(out, "\\u%04x", 0xd800 | (point >> 10));
                point = 0xdc00 | (point & 0x3ff);
            }
            append(out, "\\u%04x", point);
        }
    }
}

struct process_file {
    const char *name;
    char *value, *error;
};

static bool process_file_read(struct process_file *file, const char *directory, bool trim) {
    char path[PATH_MAX], data[8193];
    int size = snprintf(path, sizeof(path), "%s/%s", directory, file->name);
    if (size < 0 || (size_t)size >= sizeof(path)) return false;
    FILE *stream = fopen(path, "re");
    int failure = stream ? 0 : errno;
    if (stream) {
        size_t n = fread(data, 1, sizeof(data), stream);
        if (ferror(stream)) failure = errno;
        fclose(stream);
        if (!failure) {
            if (n == sizeof(data) || memchr(data, 0, n)) return false;
            data[n] = 0;
            if (!valid_utf8(data) || strchr(data, '\r') || (trim && !ascii(data))) return false;
            file->value = strdup(trim ? process_trim(data) : data);
            return file->value != NULL;
        }
    }
    char *error;
    if (!py_printable(path) || strpbrk(path, "'\\") ||
        asprintf(&error, "[Errno %d] %s: '%s'", failure, strerror(failure), path) < 0)
        return false;
    file->error = error;
    return true;
}

static void process_file_members(struct output *out, struct process_file *files, size_t count,
                                 bool compact, bool errors) {
    for (size_t i = 0; i < count; ++i) {
        const char *value = errors ? files[i].error : files[i].value;
        if (value) {
            process_member(out, compact, files[i].name);
            write_json_string(out, value);
        }
    }
}

static bool process_cgroup_path(const char *s, char **path) {
    if (!s) return true;
    if (!process_split_safe(s)) return false;
    while (*s) {
        const char *end = strchr(s, '\n');
        if (!strncmp(s, "0::", 3)) {
            *path = end ? strndup(s + 3, (size_t)(end - s - 3)) : strdup(s + 3);
            return *path != NULL;
        }
        if (!end) break;
        s = end + 1;
    }
    return true;
}

static void process_details_json(struct output *out, bool compact, struct process_file *files,
                                 size_t count, const char *cgroup_path) {
    append(out, "{");
    process_file_members(out, files, 2, compact, false);
    if (cgroup_path) {
        process_member(out, compact, "cgroup_path");
        write_json_string(out, cgroup_path);
        process_member(out, compact, "cgroup_metrics");
        append(out, "{");
        process_file_members(out, files + 2, count - 2, compact, false);
        append(out, "}");
    }
    for (size_t i = 0; i < count; ++i) {
        if (!files[i].error) continue;
        process_member(out, compact, "unavailable");
        append(out, "{");
        process_file_members(out, files, count, compact, true);
        append(out, "}");
        break;
    }
    append(out, "}");
}

static bool process_details(long pid, bool compact, struct output *out) {
    struct process_file files[] = {{.name = "io"}, {.name = "cgroup"}, {.name = "memory.current"},
        {.name = "memory.max"}, {.name = "cpu.stat"}, {.name = "pids.current"}, {.name = "pids.max"},
        {.name = "io.stat"}};
    char directory[PATH_MAX], *cgroup_path = NULL;
    bool ok = false;
    snprintf(directory, sizeof(directory), "/proc/%ld", pid);
    for (size_t i = 0; i < 2; ++i)
        if (!process_file_read(&files[i], directory, false)) goto done;
    if (!process_cgroup_path(files[1].value, &cgroup_path)) goto done;
    if (cgroup_path) {
        const char *relative = cgroup_path + strspn(cgroup_path, "/");
        int size = snprintf(directory, sizeof(directory), "/sys/fs/cgroup%s%s", *relative ? "/" : "", relative);
        if (size < 0 || (size_t)size >= sizeof(directory)) goto done;
        for (size_t i = 2; i < COUNT(files); ++i)
            if (!process_file_read(&files[i], directory, true)) goto done;
    }
    struct output dense = {0};
    process_details_json(&dense, true, files, COUNT(files), cgroup_path);
    if (dense.overflow) goto done;
    size_t chars = 0;
    const unsigned char *s = (const unsigned char *)dense.bytes, *preview_end = s;
    while (*s) {
        path_point(&s);
        if (++chars == 3000) preview_end = s;
    }
    if (chars > 3000) {
        dense.bytes[preview_end - (const unsigned char *)dense.bytes] = 0;
        struct output bounded = {0};
        append(&bounded, compact ? "{\"truncated\":true,\"preview\":" : "{\"truncated\": true, \"preview\": ");
        write_json_string(&bounded, dense.bytes);
        append(&bounded, compact ? ",\"total_chars\":%zu}" : ", \"total_chars\": %zu}", chars);
        if (bounded.overflow) goto done;
        if (compact) append(out, "%s", bounded.bytes);
        else process_ascii_json(out, bounded.bytes);
        ok = !out->overflow;
        goto done;
    }
    if (compact)
        append(out, "%s", dense.bytes);
    else {
        struct output pretty = {0};
        process_details_json(&pretty, false, files, COUNT(files), cgroup_path);
        if (pretty.overflow) goto done;
        process_ascii_json(out, pretty.bytes);
    }
    ok = !out->overflow;
done:
    for (size_t i = 0; i < COUNT(files); ++i) {
        free(files[i].value);
        free(files[i].error);
    }
    free(cgroup_path);
    return ok;
}

static bool process_live(const struct process_row *row) {
    return row->state[0] != 'Z' && row->state[0] != 'X';
}

static int process_inspect_render(long pid, const struct process_row *root, bool in_tree, bool json,
                                  struct process_row **index, size_t count, struct process_row **queue,
                                  size_t descendants, long limit, struct output *out) {
    size_t shown = descendants < (size_t)limit ? descendants : (size_t)limit;
    bool alive = !in_tree || process_live(root);
    if (json) {
        append(out, "{\"process\":");
        process_row_json(out, root, true, alive, in_tree, true);
        append(out, ",\"ancestors\":[");
        struct process_row *parent = in_tree ? process_find(index, count, root->ppid) : NULL;
        for (unsigned i = 0; parent && !parent->seen && i < 10; ++i) {
            if (i) append(out, ",");
            parent->seen = true;
            process_row_json(out, parent, true, process_live(parent), true, true);
            parent = process_find(index, count, parent->ppid);
        }
        append(out, "],\"descendants\":[");
        for (size_t i = 0; i < shown; ++i) {
            if (i) append(out, ",");
            process_row_json(out, queue[i], true, process_live(queue[i]), true, true);
        }
        append(out, "],\"descendants_total\":%zu,\"details\":", descendants);
    } else {
        struct output summary = {0};
        process_row_json(&summary, root, false, alive, in_tree, true);
        if (summary.overflow) return DEFER;
        append(out, "PID %ld: ", pid);
        process_ascii_json(out, summary.bytes);
        append(out, "\nDescendants: %zu\n", descendants);
        for (size_t i = 0; i < shown; ++i) {
            struct process_row *child = queue[i];
            const unsigned char *end = (const unsigned char *)child->command;
            for (unsigned j = 0; j < 400 && *end; ++j) path_point(&end);
            append(out, "  %ld %s %ld KiB %.*s\n", child->pid, child->state, child->rss,
                   (int)(end - (const unsigned char *)child->command), child->command);
        }
        append(out, "IO/cgroup: ");
    }
    if (!process_details(pid, json, out)) return DEFER;
    append(out, json ? "}\n" : "\n");
    return 0;
}

static int process_inspect_tree(long pid, struct process_row *health, char *text, long limit,
                                bool json, struct output *out) {
    size_t capacity = 1;
    for (const char *s = text; *s; ++s)
        if (*s == '\n' && ++capacity > PROCESS_ROW_LIMIT) return DEFER;
    if (!process_split_safe(text)) return DEFER;
    struct process_row *rows = calloc(capacity, sizeof(*rows));
    struct process_row **index = malloc(capacity * sizeof(*index)), **queue = malloc(capacity * sizeof(*queue));
    size_t count = 0, descendants = 0;
    int rc = DEFER;
    if (!rows || !index || !queue || !process_table(text, rows, index, &count)) goto done;
    struct process_row *root = process_find(index, count, pid);
    bool in_tree = root != NULL;
    if (!root) root = health;
    root->seen = true;
    /* Keep sibling order from ps, using the sorted index only for PID lookup. */
    for (size_t i = 0; i < count; ++i) {
        struct process_row *row = rows + i;
        struct process_row *parent = row->ppid == pid ? root : process_find(index, count, row->ppid);
        if (!parent) continue;
        if (parent->last_child) parent->last_child->next_sibling = row;
        else parent->first_child = row;
        parent->last_child = row;
    }
    struct process_row *parent = root;
    size_t next = 0;
    for (;;) {
        for (struct process_row *child = parent->first_child; child; child = child->next_sibling) {
            if (child->seen) continue;
            child->seen = true;
            queue[descendants++] = child;
        }
        if (next >= descendants) break;
        parent = queue[next++];
    }
    rc = process_inspect_render(pid, root, in_tree, json, index, count, queue, descendants, limit, out);
done:
    free(rows);
    free(index);
    free(queue);
    return rc;
}

static int process_inspect_read(long pid, const char *operand, long limit, int64_t deadline,
                                bool json, struct output *out) {
    char *health_text = NULL, *tree = NULL;
    struct process_row health = {.pid = pid};
    int rc = process_ps(operand, PROCESS_HEALTH, deadline, &health_text);
    if (rc == 0) {
        char *line = health_text, *fields[5];
        if (!process_split_safe(health_text)) {
            rc = DEFER;
        } else if (process_fields(&line, fields, 5) != 5 || *process_skip_space(line)) {
            fputs("cops: ps returned an unexpected process record\n", stderr);
            rc = 2;
        } else if (!process_number(fields[0], &health.pid) || !process_stats(&health, fields[3], fields[4])) {
            rc = DEFER;
        } else {
            health.state = fields[1];
            health.elapsed = fields[2];
            if (*health.state == 'Z') rc = 1;
        }
    }
    if (rc == 1) {
        if (json) {
            append(out, "{\"process\":");
            process_row_json(out, &health, true, false, false, false);
            append(out, ",\"descendants\":[],\"descendants_total\":0}\n");
        } else {
            append(out, "PID %ld: not alive\n", pid);
        }
    } else if (rc == 0) {
        rc = process_ps(operand, PROCESS_TREE, deadline, &tree);
        if (!rc) rc = process_inspect_tree(pid, &health, tree, limit, json, out);
    }
    free(health_text);
    free(tree);
    return rc;
}

static int process_read(int id, int argc, char **argv, bool json, struct output *out) {
    long pid = 0, limit = 20;
    bool positional = false;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (!positional && !strcmp(arg, "--")) {
            positional = true;
        } else if (!positional && !strcmp(arg, "--json")) {
            json = true;
        } else if (!positional && id == 133 && !strcmp(arg, "--limit")) {
            if (++i == argc || !positive(argv[i], &limit)) return DEFER;
        } else if (!positional && id == 133 && !strncmp(arg, "--limit=", 8)) {
            if (!positive(arg + 8, &limit)) return DEFER;
        } else if (pid || !positive(arg, &pid) || pid > INT_MAX) {
            return DEFER;
        }
    }
    if (!pid) return DEFER;
    char operand[32];
    snprintf(operand, sizeof(operand), "%ld", pid);
    int64_t deadline = clock_ms() + PROCESS_TIMEOUT_MS;
    return id == 132 ? process_usage_read(pid, operand, deadline, json, out)
                     : process_inspect_read(pid, operand, limit, deadline, json, out);
}
