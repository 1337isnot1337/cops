#ifdef COPS_MAIL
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
    json_t *previews = mail_summary(170, rows, limit, 0, true);
    if (!previews) {
        fputs("cops: unexpected Agent Mail inbox response\n", stderr);
        /* A consuming request cannot be retried. Keep the recovery IDs. */
        size_t i;
        json_t *row;
        json_array_foreach(rows, i, row) {
            json_int_t number = mail_number(row, "id");
            if (number > 0) fprintf(stderr, "cops: recover with 171 %" JSON_INTEGER_FORMAT "\n", number);
        }
        json_decref(rows);
        return 2;
    }
    json_decref(rows);
    signal(SIGPIPE, SIG_IGN);
    int status = mail_print(id, previews, json);
    json_decref(previews);
    if (ferror(stdout) || fflush(stdout)) return errno == EPIPE ? 0 : 2;
    return status;
}
#endif
