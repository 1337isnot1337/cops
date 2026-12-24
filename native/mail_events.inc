/* A delivery cursor is scoped to the bound project and recipient. Never advance
 * it from a message ID, or expose it until the entire page has been checked. */
static bool mail_delivery_cursor(const char *text, json_int_t *cursor) {
    size_t digits = strspn(text, "0123456789");
    if (!digits || (text[digits] && strcmp(text + digits, "+"))) return false;
    errno = 0;
    intmax_t value = strtoimax(text, NULL, 10);
    if (errno || value > INT64_MAX) return false;
    *cursor = (json_int_t)value;
    return true;
}

static bool mail_event_string(json_t *row, const char *key) {
    return json_string_length(json_object_get(row, key)) > 0;
}

/* JSON output needs a copy holding only the published fields. Text output reads
 * the checked source directly. Either way the caller owns one reference. */
static json_t *mail_event_page(json_t *source, json_int_t after, long limit, bool position, bool copy) {
    json_t *events = json_object_get(source, "events");
    json_t *oldest_field = json_object_get(source, "oldest_available_cursor");
    json_int_t oldest = mail_number(source, "oldest_available_cursor");
    json_int_t tail = mail_number(source, "tail_cursor"), next = mail_number(source, "next_cursor");
    json_t *more = json_object_get(source, "has_more");
    size_t count = json_array_size(events);
    if (!json_is_array(events) || !json_is_boolean(more) ||
        (json_is_null(oldest_field) ? count != 0 : oldest < 0 || oldest > tail) ||
        next < after || next > tail || count > (size_t)limit ||
        (position && (count || next != tail || json_is_true(more))) ||
        (json_is_true(more) && (!count || next == tail)))
        return NULL;

    json_t *page = !copy ? json_incref(source) :
        json_pack("{s:[],s:I,s:O,s:O,s:I}", "events", "next_cursor", next,
                  "has_more", more, "oldest_available_cursor", oldest_field, "tail_cursor", tail);
    if (!page) return NULL;
    json_t *rows = json_object_get(page, "events"), *row;
    json_int_t previous = after;
    size_t i;
    json_array_foreach(events, i, row) {
        json_int_t cursor = mail_number(row, "cursor"), id = mail_number(row, "message_id");
        if (cursor <= previous || cursor < oldest || cursor > next || id < 1 ||
            !mail_event_string(row, "kind") || !mail_event_string(row, "delivered_ts") ||
            !mail_event_string(row, "from") || !mail_event_string(row, "importance") ||
            !json_is_string(json_object_get(row, "subject")) ||
            !json_is_boolean(json_object_get(row, "ack_required")))
            goto fail;
        previous = cursor;
        if (!copy) continue;
        json_t *header = json_pack("{s:I,s:I,s:O,s:O,s:O,s:O,s:O,s:O}", "cursor", cursor,
            "message_id", id, "kind", json_object_get(row, "kind"),
            "delivered_ts", json_object_get(row, "delivered_ts"), "from", json_object_get(row, "from"),
            "subject", json_object_get(row, "subject"), "importance", json_object_get(row, "importance"),
            "ack_required", json_object_get(row, "ack_required"));
        if (!header || json_array_append_new(rows, header)) goto fail;
    }
    if (!position && next != previous) goto fail;
    return page;
fail:
    json_decref(page);
    return NULL;
}

/* Ordinary UTF-8 stays readable. ASCII controls, C1 controls and Unicode
 * line/bidi separators cannot create a new field, checkpoint or terminal command. */
static void mail_event_column(json_t *value) {
    const unsigned char *s = (const unsigned char *)json_string_value(value);
    size_t n = json_string_length(value), start = 0;
    for (size_t i = 0; i < n; ++i) {
        unsigned c = s[i], point = 0;
        size_t width = 1;
        if (c >= 32 && c < 127 && c != '\\') continue;
        if (c == 0xc2 && i + 1 < n && s[i + 1] <= 0x9f) {
            point = s[i + 1];
            width = 2;
        } else if (c == 0xd8 && i + 1 < n && s[i + 1] == 0x9c) {
            point = 0x061c;
            width = 2;
        } else if (c == 0xe2 && i + 2 < n &&
                   ((s[i + 1] == 0x80 && (s[i + 2] == 0x8e || s[i + 2] == 0x8f ||
                                           (s[i + 2] >= 0xa8 && s[i + 2] <= 0xae))) ||
                    (s[i + 1] == 0x81 && s[i + 2] >= 0xa6 && s[i + 2] <= 0xaf))) {
            point = ((s[i + 1] & 63) << 6) | (s[i + 2] & 63) | 0x2000;
            width = 3;
        } else if (c > 127) continue;
        fwrite(s + start, 1, i - start, stdout);
        if (width > 1) printf("\\u%04x", point);
        else if (c == '\\') fputs("\\\\", stdout);
        else if (c == '\t') fputs("\\t", stdout);
        else if (c == '\n') fputs("\\n", stdout);
        else if (c == '\r') fputs("\\r", stdout);
        else printf("\\x%02x", c);
        i += width - 1;
        start = i + 1;
    }
    fwrite(s + start, 1, n - start, stdout);
}

static void mail_event_text(json_t *page, json_int_t after, bool position) {
    json_int_t next = mail_number(page, "next_cursor");
    if (position) {
        printf("%" JSON_INTEGER_FORMAT "\n", next);
        return;
    }
    json_t *rows = json_object_get(page, "events"), *row;
    size_t i;
    json_array_foreach(rows, i, row) {
        printf("%" JSON_INTEGER_FORMAT "\t", mail_number(row, "message_id"));
        mail_event_column(json_object_get(row, "from"));
        putchar('\t');
        mail_event_column(json_object_get(row, "subject"));
        const char *importance = mail_string(row, "importance");
        if (importance && (!strcmp(importance, "high") || !strcmp(importance, "urgent")))
            printf("\t%s", importance);
        if (json_is_true(json_object_get(row, "ack_required"))) fputs("\tACK", stdout);
        putchar('\n');
    }
    if (next != after)
        printf("%" JSON_INTEGER_FORMAT "%s\n", next,
               json_is_true(json_object_get(page, "has_more")) ? "+" : "");
}

static int mail_events(int id, int argc, char **argv, bool json, struct output *out) {
    (void)out;
    if (argc && !strcmp(argv[0], "--")) {
        --argc;
        ++argv;
    }
    json_int_t after = 0;
    long limit = 20;
    if (argc > 2 || (argc && !mail_delivery_cursor(argv[0], &after)) ||
        (argc == 2 && (!positive(argv[1], &limit) || limit > 1000))) return DEFER;
    bool position = argc == 0;
    const char *project = mail_setting("project"), *agent = mail_setting("agent");
    if (!project || !agent) {
        fputs("cops: set COPS_MAIL_PROJECT and COPS_MAIL_AGENT or use a bound session\n", stderr);
        return 2;
    }
    json_t *args = json_pack("{s:s,s:s}", "project_key", project, "agent_name", agent);
    if (!args) return 2;
    int bad = position ? json_object_set_new(args, "position_now", json_true()) :
        json_object_set_new(args, "after", json_integer(after)) ||
        json_object_set_new(args, "limit", json_integer(limit));
    json_t *result = bad ? NULL : mail_tool("fetch_inbox_events", args);
    json_decref(args);
    if (!result) return 2;
    json_t *page = mail_event_page(result, after, limit, position, json);
    json_decref(result);
    if (!page) {
        fputs("cops: invalid Agent Mail delivery page\n", stderr);
        return 2;
    }
    signal(SIGPIPE, SIG_IGN);
    int status = 0;
    if (json) status = mail_print(id, page, true);
    else mail_event_text(page, after, position);
    json_decref(page);
    if (ferror(stdout) || fflush(stdout)) return errno == EPIPE ? 0 : 2;
    return status;
}
