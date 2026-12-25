#ifdef COPS_MAIL
/* Agent clients that give every command they run their own session ID. This order
 * applies only when the process tree does not show which client is innermost. */
enum { MAIL_ANTIGRAVITY, MAIL_CODEX, MAIL_CLAUDE, MAIL_CLIENTS };
enum { MAIL_HIDDEN_ANCESTRY = -2 };
static const char *const mail_client_env[MAIL_CLIENTS] = {
    "ANTIGRAVITY_CONVERSATION_ID", "CODEX_THREAD_ID", "CLAUDE_CODE_SESSION_ID"};

/* The starting environment of a process as NUL-terminated entries, or NULL when unreadable. */
static char *mail_environ(pid_t pid, size_t *size) {
    char path[48];
    snprintf(path, sizeof(path), "/proc/%ld/environ", (long)pid);
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return NULL;
    size_t room = 1 << 15, used = 0;
    char *data = malloc(room);
    while (data) {
        ssize_t n = read(fd, data + used, room - used - 1);
        if (n < 0 && errno == EINTR) continue;
        if (n == 0) break;
        char *next = NULL;
        if (n > 0) {
            used += (size_t)n;
            next = used < room - 1 ? data : room > 1 << 23 ? NULL : realloc(data, room *= 2);
        }
        if (!next) free(data);
        data = next;
    }
    close(fd);
    if (data) data[used] = 0;
    *size = used;
    return data;
}

static pid_t mail_parent(pid_t pid) {
    char path[48], stat[512];
    snprintf(path, sizeof(path), "/proc/%ld/stat", (long)pid);
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) return 0;
    ssize_t n = read(fd, stat, sizeof(stat) - 1);
    close(fd);
    if (n <= 0) return 0;
    stat[n] = 0;
    /* The command name can contain spaces and parentheses. The fields resume after the last one. */
    const char *rest = strrchr(stat, ')');
    long parent = 0;
    return rest && sscanf(rest + 1, " %*c %ld", &parent) == 1 ? (pid_t)parent : 0;
}

/* A client sets its session ID for the commands it starts and does not start with it
 * itself. Walking up from this command, the first client variable an ancestor lacks
 * therefore belongs to the innermost client. Return -1 for IDs introduced together.
 * A hidden parent is different: an outer client's mailbox could be mistaken for ours. */
static int mail_innermost(const char *const ids[MAIL_CLIENTS]) {
    pid_t pid = getppid();
    for (int level = 0; level < 64 && pid > 1; ++level) {
        size_t size;
        char *env = mail_environ(pid, &size);
        if (!env) return MAIL_HIDDEN_ANCESTRY;
        int missing = -1, count = 0;
        for (int i = 0; i < MAIL_CLIENTS; ++i) {
            if (!ids[i]) continue;
            size_t name = strlen(mail_client_env[i]);
            bool inherited = false;
            for (const char *entry = env; entry < env + size; entry += strlen(entry) + 1)
                if (!strncmp(entry, mail_client_env[i], name) && entry[name] == '=' && !strcmp(entry + name + 1, ids[i]))
                    inherited = true;
            if (inherited) continue;
            missing = i;
            ++count;
        }
        free(env);
        if (count) return count == 1 ? missing : -1;
        pid = mail_parent(pid);
    }
    return MAIL_HIDDEN_ANCESTRY;
}

/* Bind once per process. Prefer explicit CLI environment settings. A session hook
 * can share the same identity with all shell invocations by writing a private file. */
static json_t *mail_binding(void) {
    static bool loaded;
    static json_t *binding;
    if (loaded) return binding;
    loaded = true;
    const char *ids[MAIL_CLIENTS];
    int client = -1, present = 0;
    for (int i = 0; i < MAIL_CLIENTS; ++i) {
        ids[i] = getenv(mail_client_env[i]);
        if (ids[i] && !*ids[i]) ids[i] = NULL;
        if (!ids[i]) continue;
        if (client < 0) client = i;
        ++present;
    }
    /* One agent can start another. The inner one's commands inherit both session IDs. */
    int inner = present > 1 ? mail_innermost(ids) : -1;
    if (inner >= 0) client = inner;
    const char *session = getenv("COPS_MAIL_SESSION");
    /* An explicit value that names an enclosing client's session was inherited from it. */
    for (int i = 0; session && inner != -1 && i < MAIL_CLIENTS; ++i) {
        size_t n = ids[i] && i != inner ? strlen(ids[i]) : 0;
        if (n && !strncmp(session, ids[i], n) && (!session[n] || session[n] == '.')) session = NULL;
    }
    /* A nested client can also inherit a Codex child's PARENT.THREAD binding. */
    if (session && inner != -1 && inner != MAIL_CODEX && ids[MAIL_CODEX]) {
        const char *parent = getenv("CODEX_SESSION_ID");
        size_t n = parent ? strlen(parent) : 0;
        if (n && !strncmp(session, parent, n) &&
            (!session[n] || (session[n] == '.' && !strcmp(session + n + 1, ids[MAIL_CODEX]))))
            session = NULL;
    }
    if (inner == MAIL_HIDDEN_ANCESTRY && (!session || !*session)) return NULL;
    char pair[181];
    if ((!session || !*session) && client >= 0) {
        session = ids[client];
        const char *parent = client == MAIL_CODEX ? getenv("CODEX_SESSION_ID") : NULL;
        if (parent && *parent && strcmp(parent, session)) {
            /* SubagentStart registers the parent session and executing agent ID.
             * Resolve only this pair, even if the parent has an active mailbox. */
            if (strchr(parent, '.') || strchr(session, '.')) return NULL;
            int length = snprintf(pair, sizeof(pair), "%s.%s", parent, session);
            if (length < 0 || (size_t)length >= sizeof(pair)) return NULL;
            session = pair;
        }
    }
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

/* Repeating the command cannot bind the session, and a guessed identity would read
 * someone else's mail. Say both, and name every variable a manual setup needs. */
static bool mail_identity(const char **project, const char **agent) {
    *project = mail_setting("project");
    *agent = mail_setting("agent");
    if (*project && *agent) return true;
    fputs("cops: this session has no mailbox, so every mail command will fail. Continue without mail. "
          "If you were given an identity, set COPS_MAIL_URL, COPS_MAIL_PROJECT and COPS_MAIL_AGENT\n", stderr);
    return false;
}
#endif
