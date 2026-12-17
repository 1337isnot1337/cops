/* Local unit reads use the same systemctl calls and C locale as service_read.
 * SSH, saves and custom operation deadlines stay with the Python handler. */
static void service_properties(char *text, struct output *out) {
    if (out->json) append(out, "{\"lines\":[");
    bool first = true;
    const unsigned char *p = (unsigned char *)text;
    while (*p) {
        char *line = (char *)p;
        while (*p) {
            char *start = (char *)p;
            unsigned cp = path_point(&p);
            if ((cp >= 10 && cp <= 13) || (cp >= 28 && cp <= 30) || cp == 0x85 ||
                cp == 0x2028 || cp == 0x2029) {
                *start = 0;
                if (cp == '\r' && *p == '\n') ++p;
                break;
            }
        }
        if (out->json) {
            if (!first) append(out, ",");
            write_json_string(out, line);
        } else append(out, "%s\n", line);
        first = false;
    }
    if (out->json) append(out, "]}\n");
    else if (first) append(out, "\n");
}

#ifdef COPS_JANSSON
static int service_state_rows(char *text, bool usage, int status, struct output *out) {
    static const char *fields[] = {"Id", "ActiveState", "SubState", "ExecMainStatus",
                                   "MainPID", "MemoryCurrent", "CPUUsageNSec", "TasksCurrent"};
    if (!process_split_safe(text)) return DEFER;
    bool empty = true, missing = status == 4;
    if (out->json) append(out, "{\"units\":[");
    for (char *block = process_trim(text), *next; block; block = next) {
        next = strstr(block, "\n\n");
        if (next) {
            *next = 0;
            next += 2;
        }
        json_auto_t *row = json_object();
        if (!row) return DEFER;
        char *line;
        while ((line = strsep(&block, "\n"))) {
            char *value = strchr(line, '=');
            if (!value) continue;
            *value++ = 0;
            if (json_object_set_new(row, line, json_string(value))) return DEFER;
        }
        const char *name = json_string_value(json_object_get(row, "Id"));
        if (!name || !*name) continue;
        const char *load = json_string_value(json_object_get(row, "LoadState"));
        bool absent = load && !strcmp(load, "not-found");
        missing |= absent;
        if (out->json) {
            if (!empty) append(out, ",");
            if (!render_value(out, row, true, 0)) return DEFER;
        } else {
            append(out, "%s", name);
            for (size_t i = 1; i < (usage ? COUNT(fields) : 4); ++i) {
                const char *s = json_string_value(json_object_get(row, fields[i]));
                append(out, "\t%s", s ? s : "");
            }
            append(out, "%s\n", absent ? "\tnot-found" : "");
        }
        empty = false;
    }
    if (out->json) append(out, "]}\n");
    else if (empty) append(out, "\n");
    return missing || empty;
}

static int service_journal(const char *unit, char *text, char *error, struct output *out) {
    if (!process_split_safe(error)) return DEFER;
    error = process_trim(error);
    size_t size = strlen(text);
    if (size && text[size - 1] == '\n') text[size - 1] = 0;
    if (out->json) {
        append(out, "{\"unit\":");
        write_json_string(out, unit);
        append(out, ",\"text\":");
        write_json_string(out, text);
        append(out, ",\"warning\":");
        write_json_string(out, error);
        append(out, "}\n");
    } else append(out, "%s%s%s\n", text, *text && *error ? "\n" : "", error);
    return 0;
}

static int service_timer_rows(char *text, struct output *out) {
    if (out->json) {
        json_auto_t *rows = json_loads(text, JSON_DECODE_ANY, NULL);
        if (!rows) return DEFER;
        append(out, "{\"timers\":");
        if (!render_value(out, rows, true, 0)) return DEFER;
        append(out, "}\n");
        return 0;
    }
    if (!process_split_safe(text)) return DEFER;
    char *line;
    while ((line = strsep(&text, "\n"))) {
        char *p = process_skip_space(line);
        if (!*p) continue;
        char *dst = line;
        while (*p) {
            if (dst != line) *dst++ = ' ';
            while (*p && !process_space((unsigned char)*p)) *dst++ = *p++;
            p = process_skip_space(p);
        }
        *dst = 0;
        append(out, "%s\n", line);
    }
    if (!out->size) append(out, "\n");
    return 0;
}
#endif

static int service_result(int id, const char *const cmd[], int status, char *text, char *error,
                          struct output *out) {
    if (id == 141 || id == 142) {
        if (!process_split_safe(text) || !process_split_safe(error)) return DEFER;
        text = process_trim(text);
        error = process_trim(error);
        if (!*text || *error) {
            if (*error) fprintf(stderr, "cops: %s\n", error);
            else fprintf(stderr, "cops: systemctl exited %d\n", status);
            return 2;
        }
        if (out->json) {
            append(out, "{\"%s\":", id == 141 ? "active" : "enabled");
            write_json_string(out, text);
            append(out, "}\n");
        } else append(out, "%s\n", text);
        return status;
    }
    if (status && !(id == 144 && status == 4)) {
        if (!process_split_safe(error)) return DEFER;
        error = process_trim(error);
        const unsigned char *p = (unsigned char *)error;
        for (size_t i = 0; i < 1200 && *p; ++i) path_point(&p);
        error[p - (unsigned char *)error] = 0;
        if (id == 144) {
            if (*error) fprintf(stderr, "cops: %s\n", error);
            else fprintf(stderr, "cops: systemctl exited %d\n", status);
        } else fprintf(stderr, "cops: %s %s %s: %s\n", cmd[0], cmd[1], cmd[2], *error ? error : "command failed");
        return 2;
    }
#ifdef COPS_JANSSON
    if (id == 144) return service_state_rows(text, strstr(cmd[3], ",MainPID") != NULL, status, out);
    if (id == 145) return service_journal(cmd[5], text, error, out);
    if (id == 146) return service_timer_rows(text, out);
#endif
    if (id == 143) service_properties(text, out);
    else {
        if (!ascii(text)) return DEFER;
        text = process_trim(text);
        long pid;
        errno = 0;
        if (strncmp(text, "MainPID=", 8) || !process_number(text + 8, &pid)) {
            if (errno == ERANGE) return DEFER;
            fputs("cops: systemd did not return a MainPID\n", stderr);
            return 2;
        }
        append(out, out->json ? "{\"pid\":%ld}\n" : "%ld\n", pid);
    }
    return 0;
}

static int service_request(int id, int argc, char **argv, bool json, struct output *out,
                           const char *const cmd[]) {
    struct capture cap;
    int rc = capture_c_locale(cmd, 30000, &cap);
    if (rc) return rc == 124 ? capture_timeout(cmd, 30) : rc;
    char *text = process_captured(cap.out_fd, PROCESS_TABLE_LIMIT);
    char *error = process_captured(cap.err_fd, 16384);
    out->json = json;
    out->capacity = 8192;
    rc = text && error ? service_result(id, cmd, cap.status, text, error, out) : DEFER;
    free(text);
    free(error);
#ifdef COPS_JANSSON
    if (rc == DEFER || out->overflow || (out->large && !json && !render_preview(out))) {
        release_output(out);
        *out = (struct output){0};
        rc = captured_compatibility(id, argc, argv, json, &cap, cmd, false);
    }
#else
    (void)argc;
    (void)argv;
#endif
    capture_close(&cap);
    return rc;
}

#ifdef COPS_JANSSON
static int service_query(int id, int argc, char **argv, bool json, struct output *out) {
    const char *units[64], *since = NULL;
    size_t count = 0;
    long lines = 20;
    bool system = false, usage = false, all = false, done = false;
    for (int i = 0; i < argc; ++i) {
        const char *s = argv[i], *arg;
        if (count && *s == '-') done = true;
        if (!strcmp(s, "--system")) system = true;
        else if (!strcmp(s, "--json")) json = true;
        else if (id == 144 && (!strcmp(s, "-u") || !strcmp(s, "--usage"))) usage = true;
        else if (id == 146 && !strcmp(s, "--all")) all = true;
        else if (id == 145 && (arg = numeric_option(argc, argv, &i, 'n', "--lines"))) {
            if (!positive(arg, &lines)) return DEFER;
        } else if (id == 145 && !strcmp(s, "--since") && i + 1 < argc) {
            since = argv[++i];
            if (*since == '-' || !valid_utf8(since)) return DEFER;
        } else if (id == 145 && !strncmp(s, "--since=", 8)) since = s + 8;
        else if (*s == '-' || done || !valid_utf8(s) || count == COUNT(units)) return DEFER;
        else units[count++] = s;
    }
    if ((id == 144 && !count) || (id == 145 && count != 1)) return DEFER;
    const char *scope = system ? "--system" : "--user";
    if (id == 145) {
        char limit[32];
        snprintf(limit, sizeof(limit), "%ld", lines);
        const char *cmd[] = {"journalctl", scope, "--no-pager", "--output=cat", "--unit", units[0],
                             "--lines", limit, since && *since ? "--since" : NULL, since, NULL};
        return service_request(id, argc, argv, json, out, cmd);
    }
    const char *cmd[COUNT(units) + 8] = {"systemctl", scope};
    size_t n = 2;
    if (id == 144) {
        cmd[n++] = "show";
        cmd[n++] = usage ? "--property=LoadState,Id,ActiveState,SubState,ExecMainStatus,MainPID,MemoryCurrent,CPUUsageNSec,TasksCurrent"
                         : "--property=LoadState,Id,ActiveState,SubState,ExecMainStatus";
    } else {
        cmd[n++] = "list-timers";
        cmd[n++] = "--no-pager";
        if (all) cmd[n++] = "--all";
        cmd[n++] = json ? "--output=json" : "--no-legend";
    }
    cmd[n++] = "--";
    for (size_t i = 0; i < count; ++i) cmd[n++] = units[i];
    return service_request(id, argc, argv, json, out, cmd);
}
#endif

static int service_read(int id, int argc, char **argv, bool json, struct output *out) {
    const char *unit = NULL;
    char properties[32][128];
    size_t count = 0;
    bool system = false, done = false;
    for (int i = 0; i < argc; ++i) {
        const char *s = argv[i];
        if (!strcmp(s, "--system") || !strcmp(s, "--json")) {
            if (count) done = true;
            if (!strcmp(s, "--system")) system = true;
            else json = true;
        } else if (*s == '-' || !valid_utf8(s)) return DEFER;
        else if (!unit) unit = s;
        else {
            if (id != 143 || done || count == COUNT(properties) || !isalpha((unsigned char)*s) ||
                strlen(s) >= sizeof(*properties) - 11) return DEFER;
            for (const char *p = s; *p; ++p)
                if (!isalnum((unsigned char)*p)) return DEFER;
            snprintf(properties[count++], sizeof(*properties), "--property=%s", s);
        }
    }
    if (!unit || (id == 143 && !count)) return DEFER;
    const char *cmd[COUNT(properties) + 7] = {"systemctl"};
    size_t n = 1;
    if (!system) cmd[n++] = "--user";
    cmd[n++] = id == 141 ? "is-active" : id == 142 ? "is-enabled" : "show";
    if (id == 140) cmd[n++] = "--property=MainPID";
    for (size_t i = 0; i < count; ++i) cmd[n++] = properties[i];
    cmd[n++] = "--";
    cmd[n] = unit;
    return service_request(id, argc, argv, json, out, cmd);
}
