#ifdef COPS_JANSSON
#include <jansson.h>
#include <sys/mman.h>
#include <sys/wait.h>

/* Keep ripgrep's file discovery, ignores, encoding detection and match ordering. */
static int text_match_record(json_t *event, bool json, bool single, bool first,
                             char *previous, struct output *out) {
    const char *type, *path, *source;
    json_int_t number;
    if (json_unpack(event, "{s:s}", "type", &type)) return DEFER;
    if (strcmp(type, "match")) return 0;
    if (json_unpack(event, "{s:{s:{s:s},s:{s:s},s:I}}", "data", "path", "text", &path,
                    "lines", "text", &source, "line_number", &number))
        return DEFER; /* Invalid UTF-8 is base64 encoded by rg. */
    char line[TEXT_LIMIT + 1];
    size_t n = strlen(source);
    if (n && source[n - 1] == '\n') --n;
    if (n >= sizeof(line)) return DEFER;
    memcpy(line, source, n);
    line[n] = '\0';
    if (json) {
        append(out, "%s{\"path\":", first ? "" : ",");
        write_json_string(out, path);
        append(out, ",\"line\":%" JSON_INTEGER_FORMAT ",\"text\":", number);
        write_json_string(out, line);
        append(out, "}");
    } else {
        if (!single && strcmp(previous, path)) {
            if (strlen(path) > TEXT_LIMIT) return DEFER;
            strcpy(previous, path);
            if (py_printable(path))
                append(out, "%s", path);
            else
                write_json_string(out, path);
            append(out, "\n");
        }
        append(out, "%" JSON_INTEGER_FORMAT ":%s\n", number, line);
    }
    return 1;
}

static int text_search_stream(const char *const cmd[], bool single, long limit, bool json,
                              struct output *out);

static int text_search(int id, int argc, char **argv, bool json, struct output *out) {
    static const char *const patterns[] = {"^#{1,6} ", "^(async def |def |class )",
                                           "^(theorem|lemma|def|abbrev|structure|inductive) "};
    const char *cmd[80] = {"rg", "--no-config", "--json", "--line-number", "-e",
                           patterns[id - 110], "--"};
    const size_t first_path = 7;
    size_t args = first_path;
    bool single = false, paths_ended = false;
    long limit = 20;
    for (int i = 0; i < argc; ++i) {
        if (!strcmp(argv[i], "-n") || !strcmp(argv[i], "--limit")) {
            if (++i == argc || !positive(argv[i], &limit)) return DEFER;
            paths_ended = args > first_path;
        } else {
            if (argv[i][0] == '-' || paths_ended || args == COUNT(cmd) - 1) return DEFER;
            struct stat st;
            if (stat(argv[i], &st) || !(S_ISREG(st.st_mode) || S_ISDIR(st.st_mode))) return DEFER;
            single = args == first_path && S_ISREG(st.st_mode);
            cmd[args++] = argv[i];
        }
    }
    if (args == first_path) cmd[args] = ".";
    return text_search_stream(cmd, single, limit, json, out);
}

static int text_search_stream(const char *const cmd[], bool single, long limit, bool json,
                              struct output *out) {
    int errors = memfd_create("cops-rg-errors", MFD_CLOEXEC), ends[2];
    if (errors < 0) return DEFER;
    if (pipe2(ends, O_CLOEXEC)) {
        close(errors);
        return DEFER;
    }
    pid_t child = fork();
    if (!child) {
        int input = open("/dev/null", O_RDONLY | O_CLOEXEC);
        if (input < 0 || dup2(input, STDIN_FILENO) < 0 ||
            dup2(ends[1], STDOUT_FILENO) < 0 || dup2(errors, STDERR_FILENO) < 0)
            _exit(127);
        capture_exec(cmd);
        _exit(127);
    }
    close(ends[1]);
    FILE *stream = child >= 0 ? fdopen(ends[0], "r") : NULL;
    if (!stream) close(ends[0]);
    bool complete = stream != NULL;
    long count = 0;
    if (stream) {
        char record[4 * TEXT_LIMIT], previous[TEXT_LIMIT + 1] = "";
        if (json) append(out, "{\"matches\":[");
        while (count < limit && !out->overflow && fgets(record, sizeof(record), stream)) {
            /* Bound memory even if a single source line is arbitrarily long. */
            json_t *event = strchr(record, '\n') ? json_loads(record, 0, NULL) : NULL;
            int match = event ? text_match_record(event, json, single, count == 0, previous, out)
                              : DEFER;
            json_decref(event);
            if (match == DEFER) {
                complete = false;
                break;
            }
            count += match;
        }
        if (ferror(stream) || out->overflow) complete = false;
        fclose(stream);
        if (json) append(out, "]}\n");
    }

    bool cut = count == limit;
    int status = 0;
    if (child > 0) {
        if (!complete || cut) kill(child, SIGTERM);
        pid_t ended;
        do {
            ended = waitpid(child, &status, 0);
        } while (ended < 0 && errno == EINTR);
        if (ended != child) complete = false;
    }
    struct stat st;
    if (fstat(errors, &st) || st.st_size) complete = false;
    close(errors);
    if (!complete) return DEFER;
    if ((WIFEXITED(status) && WEXITSTATUS(status) <= 1) ||
        (cut && WIFSIGNALED(status) && (WTERMSIG(status) == SIGTERM || WTERMSIG(status) == SIGPIPE)))
        return count ? 0 : 1;
    return DEFER;
}
#endif
