#ifdef COPS_MAIL
static json_t *mail_next_previews(json_t *rows, long limit) {
    if (!json_is_array(rows) || json_array_size(rows) > (size_t)limit) return NULL;
    json_t *previews = mail_rows(170, rows, 0);
    if (!previews) return NULL;
    json_t *preview;
    size_t i;
    json_array_foreach(previews, i, preview) {
        json_t *body = json_object_get(json_array_get(rows, i), "body_md");
        if (!json_is_string(body)) goto fail;
        const char *text = json_string_value(body);
        size_t length = json_string_length(body), end = 0;
        /* Jansson strings are valid UTF-8. Count code points, including embedded NULs. */
        for (unsigned points = 0; points < 320 && end < length; ++points) {
            ++end;
            while (end < length && ((unsigned char)text[end] & 0xc0) == 0x80) ++end;
        }
        if (json_object_set_new(preview, "body_md", json_stringn(text, end)) ||
            json_object_set_new(preview, "truncated", json_boolean(end < length))) goto fail;
    }
    return previews;
fail:
    json_decref(previews);
    return NULL;
}

static void mail_next_print(json_t *previews) {
    size_t i;
    json_t *row;
    json_array_foreach(previews, i, row) {
        json_int_t id = mail_number(row, "id");
        printf("%" JSON_INTEGER_FORMAT "\t", id);
        mail_column(mail_string(row, "from"));
        putchar('\t');
        mail_column(mail_string(row, "subject"));
        if (json_is_true(json_object_get(row, "ack_required"))) fputs("\tACK", stdout);
        putchar('\n');
        json_t *body = json_object_get(row, "body_md");
        const char *text = json_string_value(body);
        size_t len = json_string_length(body);
        fwrite(text, 1, len, stdout);
        if (!len || text[len - 1] != '\n') putchar('\n');
        if (json_is_true(json_object_get(row, "truncated")))
            printf("171 %" JSON_INTEGER_FORMAT "\n", id);
    }
}

static int mail_next(int id, int argc, char **argv, bool json, struct output *out) {
    (void)out;
    long limit = 1;
    if (argc && !strcmp(argv[0], "--")) {
        --argc;
        ++argv;
    }
    if (argc > 1 || (argc && !positive(argv[0], &limit))) return DEFER;
    const char *project = mail_setting("project"), *agent = mail_setting("agent");
    if (!project || !agent) {
        fputs("cops: set COPS_MAIL_PROJECT and COPS_MAIL_AGENT or use a bound session\n", stderr);
        return 2;
    }
    json_t *args = json_pack("{s:s,s:s,s:I,s:b,s:b,s:b}", "project_key", project, "agent_name", agent,
                             "limit", (json_int_t)limit, "unread_only", 1, "mark_read", 1, "include_bodies", 1);
    if (!args) return 2;
    /* This request consumes unread messages. No path after the call may defer or replay it. */
    json_t *rows = mail_tool("fetch_inbox", args);
    json_decref(args);
    if (!rows) return 2;
    json_t *previews = mail_next_previews(rows, limit);
    json_decref(rows);
    if (!previews) {
        fputs("cops: unexpected Agent Mail inbox response\n", stderr);
        return 2;
    }
    signal(SIGPIPE, SIG_IGN);
    int status = 0;
    if (json)
        status = mail_print(id, previews, true);
    else
        mail_next_print(previews);
    json_decref(previews);
    if (ferror(stdout) || fflush(stdout)) return errno == EPIPE ? 0 : 2;
    return status;
}
#endif
