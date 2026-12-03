#ifdef COPS_MAIL
/* Bind once per process. Prefer explicit CLI environment settings. A session hook
 * can share the same identity with all shell invocations by writing a private file. */
static json_t *mail_binding(void) {
    static bool loaded;
    static json_t *binding;
    if (loaded) return binding;
    loaded = true;
    const char *session = getenv("COPS_MAIL_SESSION");
    char pair[181];
    if (!session || !*session) {
        session = getenv("CODEX_THREAD_ID");
        const char *parent = getenv("CODEX_SESSION_ID");
        if (session && *session && parent && *parent && strcmp(parent, session)) {
            /* SubagentStart registers the parent session and executing agent ID.
             * Resolve only this pair, even if the parent has an active mailbox. */
            if (strchr(parent, '.') || strchr(session, '.')) return NULL;
            int length = snprintf(pair, sizeof(pair), "%s.%s", parent, session);
            if (length < 0 || (size_t)length >= sizeof(pair)) return NULL;
            session = pair;
        }
    }
    if (!session || !*session) session = getenv("CLAUDE_CODE_SESSION_ID");
    if (!session || !*session || strlen(session) > 180 ||
        strspn(session, "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ-_.") != strlen(session) ||
        !strcmp(session, ".") || !strcmp(session, "..")) return NULL;
    const char *state = getenv("XDG_STATE_HOME"), *home = getenv("HOME");
    char *path = NULL;
    if (state && *state == '/') {
        if (asprintf(&path, "%s/cops/mail/%s.json", state, session) < 0) return NULL;
    } else if (home && *home == '/') {
        if (asprintf(&path, "%s/.local/state/cops/mail/%s.json", home, session) < 0) return NULL;
    } else return NULL;
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK);
    free(path);
    if (fd < 0) return NULL;
    struct stat info;
    if (!fstat(fd, &info) && info.st_uid == geteuid() && !(info.st_mode & 0077) &&
        S_ISREG(info.st_mode) && info.st_size > 0 && info.st_size <= 16384)
        binding = json_loadfd(fd, JSON_REJECT_DUPLICATES, NULL);
    close(fd);
    return binding;
}

static const char *mail_setting(const char *key) {
    const char *value;
    if (!strcmp(key, "url")) value = getenv("COPS_MAIL_URL");
    else if (!strcmp(key, "agent")) {
        value = getenv("COPS_MAIL_AGENT");
        if (!value || !*value) value = getenv("AGENT_MAIL_AGENT");
    } else if (!strcmp(key, "project")) {
        value = getenv("COPS_MAIL_PROJECT");
        if (!value || !*value) value = getenv("AGENT_MAIL_PROJECT");
    } else return NULL;
    if (value && *value) return value;
    json_t *item = json_object_get(mail_binding(), key);
    value = json_string_value(item);
    return value && *value && strlen(value) == json_string_length(item) ? value : NULL;
}
#endif
