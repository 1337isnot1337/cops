#ifdef COPS_MAIL
#include <jansson.h>
#include <strings.h>
#include <time.h>

/* mail_rpc borrows params. Callers own each decoded response. */
static json_t *mail_tool(const char *name, json_t *args) {
    json_t *params = json_pack("{s:s,s:O}", "name", name, "arguments", args);
    json_t *result = params ? mail_rpc("tools/call", params) : NULL;
    json_decref(params);
    return result;
}

static const char *mail_string(json_t *object, const char *key) {
    json_t *value = json_object_get(object, key);
    const char *s = json_string_value(value);
    return s && strlen(s) == json_string_length(value) ? s : NULL;
}

static json_int_t mail_number(json_t *object, const char *key) {
    json_t *value = json_object_get(object, key);
    return json_is_integer(value) ? json_integer_value(value) : -1;
}

/* Percent-encode the project key as a single URI query parameter. */
static char *mail_uri(long id, const char *project) {
    size_t size = strlen(project);
    if (size > (SIZE_MAX - 64) / 3) return NULL;
    char *uri = malloc(64 + 3 * size);
    if (!uri) return NULL;
    char *p = uri + sprintf(uri, "resource://message/%ld?project=", id);
    for (const unsigned char *s = (const unsigned char *)project; *s; ++s) {
        if ((*s < 128 && isalnum(*s)) || strchr("-._~", *s))
            *p++ = (char)*s;
        else
            p += sprintf(p, "%%%02X", *s);
    }
    *p = 0;
    return uri;
}

static bool mail_fractional_utc(const char *stamp, size_t length) {
    if (length <= 21 || stamp[19] != '.' || stamp[length - 1] != 'Z' ||
        strspn(stamp + 20, "0123456789") != length - 21) return false;
    struct tm utc = {0};
    char canonical[20];
    if (strptime(stamp, "%Y-%m-%dT%H:%M:%S", &utc) != stamp + 19 || timegm(&utc) < 0)
        return false;
    return strftime(canonical, sizeof canonical, "%Y-%m-%dT%H:%M:%S", &utc) == 19 &&
           !memcmp(canonical, stamp, 19);
}

/* A broadcast's virtual address alone does not prove this agent received it. */
static int mail_membership(json_t *message, json_t *identity, const char *agent, long id, bool *already_read) {
    const char *fields[] = {"to", "cc", "bcc"};
    const char *broadcast = NULL;
    for (size_t f = 0; f < COUNT(fields); ++f) {
        size_t i;
        json_t *value;
        json_array_foreach(json_object_get(message, fields[f]), i, value) {
            const char *name = json_string_value(value);
            if (!name || strlen(name) != json_string_length(value)) continue;
            if (!strcasecmp(name, agent)) return 1;
            if (!strncmp(name, "project:", 8)) broadcast = name;
        }
    }
    if (!broadcast) return 0;

    /* A matching delivery in this agent's inbox proves membership without
       constructing a receipt for every agent in the project. Include rereads. */
    json_t *peek = json_pack("{s:O,s:s,s:i,s:b,s:b,s:b}",
                             "project_key", json_object_get(identity, "project_key"),
                             "agent_name", agent, "limit", 64, "unread_only", 0,
                             "mark_read", 0, "include_bodies", 0);
    /* since_ts is exclusive. Sub-microsecond digits alone don't move a
       stored delivery past the start of its second. */
    const char *topic = mail_string(message, "topic"), *created = mail_string(message, "created_ts");
    if (peek && topic && *topic) json_object_set(peek, "topic", json_object_get(message, "topic"));
    size_t length = created ? strlen(created) : 0;
    if (peek && mail_fractional_utc(created, length) &&
        strspn(created + 20, "0") < (length < 27 ? length - 21 : 6)) {
        char since[21];
        snprintf(since, sizeof since, "%.19sZ", created);
        json_object_set_new(peek, "since_ts", json_string(since));
    }
    json_t *inbox = peek ? mail_tool("fetch_inbox", peek) : NULL;
    json_decref(peek);
    if (!json_is_array(inbox)) {
        if (inbox) fputs("cops: unexpected inbox response\n", stderr);
        json_decref(inbox);
        return -1;
    }
    size_t index;
    json_t *entry;
    json_array_foreach(inbox, index, entry) {
        if (mail_number(entry, "id") != id) continue;
        const char *kind = mail_string(entry, "kind");
        if (kind && !strcmp(kind, "project") && mail_number(message, "project_id") > 0 &&
            mail_number(entry, "project_id") == mail_number(message, "project_id")) {
            /* Only reuse receipts in the server's canonical microsecond format. */
            const char *stamp = mail_string(entry, "read_ts");
            *already_read = stamp && strlen(stamp) == 27 && mail_fractional_utc(stamp, 27);
            json_decref(inbox);
            return 1;
        }
    }
    json_decref(inbox);

    /* Older messages and servers without delivery metadata need the exact receipt. */
    json_t *opts = json_pack("{s:O,s:I}", "project_key", json_object_get(identity, "project_key"),
                             "message_id", (json_int_t)id);
    json_t *receipt = opts ? mail_tool("get_message_delivery_receipt", opts) : NULL;
    json_decref(opts);
    if (!receipt) return -1;
    json_t *box = json_object_get(receipt, "project_mailbox");
    const char *address = mail_string(box, "address");
    int member = 0;
    if (address && !strcmp(broadcast, address) && mail_number(receipt, "message_id") == id &&
        mail_number(message, "project_id") > 0 &&
        mail_number(receipt, "project_id") == mail_number(message, "project_id")) {
        size_t i;
        json_t *row;
        json_array_foreach(json_object_get(box, "agents"), i, row) {
            const char *name = mail_string(row, "agent");
            if (name && !strcasecmp(name, agent)) member = 1;
        }
    }
    json_decref(receipt);
    return member;
}

static json_t *mail_read(json_t *args, const char *project, const char *agent, long id) {
    char *uri = mail_uri(id, project);
    json_t *params = uri ? json_pack("{s:s}", "uri", uri) : NULL;
    json_t *resource = params ? mail_rpc("resources/read", params) : NULL;
    json_decref(params);
    if (!resource) {
        free(uri);
        return NULL;
    }
    json_t *item = json_array_get(json_object_get(resource, "contents"), 0);
    const char *location = mail_string(item, "uri"), *text = mail_string(item, "text");
    json_t *message = location && !strcmp(uri, location) && text ?
                      json_loads(text, JSON_REJECT_DUPLICATES | JSON_ALLOW_NUL, NULL) : NULL;
    free(uri);
    json_decref(resource);
    json_t *result = NULL;
    const char *from = mail_string(message, "from");
    json_t *subject = json_object_get(message, "subject");
    json_t *body = json_object_get(message, "body_md");
    if (mail_number(message, "id") != id || !from || !json_is_string(subject) || !json_is_string(body)) {
        fputs("cops: unexpected message resource\n", stderr);
    } else {
        bool already_read = false;
        int member = mail_membership(message, args, agent, id, &already_read);
        /* A sender can reread its own message. It has no delivery to mark as read. */
        if (!member && !strcasecmp(from, agent)) member = already_read = true;
        if (member == 1) {
            json_t *receipt = already_read ? NULL : mail_tool("mark_message_read", args);
            if (already_read || (mail_number(receipt, "message_id") == id &&
                                 json_is_true(json_object_get(receipt, "read"))))
                result = json_pack("{s:I,s:s,s:O,s:O}", "id", (json_int_t)id, "from", from,
                                   "subject", subject, "body_md", body);
            else if (receipt)
                fputs("cops: read receipt did not confirm this message\n", stderr);
            json_decref(receipt);
        } else if (!member) {
            fputs("cops: message is outside this agent's verified inbox\n", stderr);
        }
    }
    json_decref(message);
    return result;
}

static bool mail_send_options(int id, int argc, char **argv, json_t *args, long *number) {
    int count = 0, needed = id == 173 ? 3 : 2;
    const char *words[3];
    bool literal = false;
    for (int i = 0; i < argc; ++i) {
        if (!literal && !strcmp(argv[i], "--")) {
            literal = true;
        } else if (!literal && argv[i][0] == '-' && argv[i][1]) {
            const char *option = argv[i], *equals = strchr(option, '=');
            size_t len = equals ? (size_t)(equals - option) : strlen(option);
            const char *key = NULL;
            if (len == 5 && !strncmp(option, "--key", len)) key = "idempotency_key";
            if (id == 173 && len == 8 && !strncmp(option, "--thread", len)) key = "thread_id";
            if (id == 173 && len == 7 && !strncmp(option, "--topic", len)) key = "topic";
            if (!key || json_object_get(args, key)) return false;
            if (!equals && (++i == argc || *argv[i] == '-')) return false;
            const char *value = equals ? equals + 1 : argv[i];
            if (json_object_set_new(args, key, json_string(value))) return false;
        } else {
            if (count == needed) return false;
            words[count++] = argv[i];
        }
    }
    if (count != needed || json_object_set_new(args, "body_md", json_string(words[count - 1])))
        return false;
    if (id == 172)
        return positive(words[0], number) && !json_object_set_new(args, "message_id", json_integer(*number));
    return !json_object_set_new(args, "to", json_pack("[s]", words[0])) &&
           !json_object_set_new(args, "subject", json_string(words[1]));
}

/* The server takes paths relative to the project. */
static const char *mail_project_path(const char *path, const char *project) {
    size_t n = strlen(project);
    while (n && project[n - 1] == '/') --n;
    if (!n || strncmp(path, project, n) || path[n] != '/') return path;
    const char *rest = path + n + strspn(path + n, "/");
    return *rest ? rest : path;
}

/* The server suggests a relative path, which has no meaning for a file elsewhere. */
static void mail_outside_project(json_t *args) {
    size_t i;
    json_t *path;
    json_array_foreach(json_object_get(args, "paths"), i, path)
        if (*json_string_value(path) == '/') {
            fprintf(stderr, "cops: %s is outside project %s. 175 reserves files inside the project only\n",
                    json_string_value(path), json_string_value(json_object_get(args, "project_key")));
            return;
        }
}

static bool mail_reserve_options(int argc, char **argv, json_t *args, bool *ids_only) {
    json_t *paths = json_array();
    if (!paths || json_object_set_new(args, "paths", paths)) return false;
    const char *project = json_string_value(json_object_get(args, "project_key"));
    long ttl = 3600;
    bool literal = false, ttl_set = false;
    for (int i = 0; i < argc; ++i) {
        const char *word = argv[i];
        if (!literal && !strcmp(word, "--")) {
            literal = true;
        } else if (!literal && !strcmp(word, "-i")) {
            *ids_only = true;
        } else if (!literal && *word == '-') {
            size_t length = strcspn(word, "=");
            bool reason = length == 8 && !strncmp(word, "--reason", length);
            if (!reason && (length != 5 || strncmp(word, "--ttl", length))) return false;
            const char *value;
            if (word[length] == '=') value = word + length + 1;
            else {
                if (++i == argc || *argv[i] == '-') return false;
                value = argv[i];
            }
            if (!*value) return false;
            if (reason) {
                if (json_object_get(args, "reason") ||
                    json_object_set_new(args, "reason", json_string(value))) return false;
            } else {
                if (ttl_set || !positive(value, &ttl) || ttl < 60) return false;
                ttl_set = true;
            }
        } else if (!*word || json_array_append_new(paths, json_string(mail_project_path(word, project)))) return false;
    }
    return json_array_size(paths) && !json_object_set_new(args, "ttl_seconds", json_integer(ttl)) &&
           !json_object_set_new(args, "exclusive", json_true());
}

/* Check all operands before any RPC. Release always carries explicit numeric IDs. */
static bool mail_options(int id, int argc, char **argv, json_t *args, long *number, long *after,
                         bool *ids_only, bool *quiet) {
    if (id == 172 || id == 173) return mail_send_options(id, argc, argv, args, number);
    if (id == 175) return mail_reserve_options(argc, argv, args, ids_only);
    if (id == 170) {
        bool literal = false, bodies = false, limit = false;
        *number = 20;
        for (int i = 0; i < argc; ++i) {
            const char *s = argv[i];
            if (!literal && !strcmp(s, "--"))
                literal = true;
            else if (!literal && (!strcmp(s, "-b") || !strcmp(s, "--bodies")))
                bodies = true;
            else if (!literal && (!strcmp(s, "-q") || !strcmp(s, "--quiet")))
                *quiet = true;
            else if (!limit && !*after && *s == '@') {
                if (!positive(s + 1, after)) return false;
            } else {
                if (limit || !positive(s, number)) return false;
                limit = true;
            }
        }
        if (bodies && *quiet) return false;
        return !json_object_set_new(args, "limit", json_integer(*number + (*after != 0))) &&
               !json_object_set_new(args, "unread_only", json_true()) &&
               !json_object_set_new(args, "mark_read", json_false()) &&
               !json_object_set_new(args, "include_bodies", json_boolean(bodies));
    }
    if (argc && !strcmp(argv[0], "--")) {
        --argc;
        ++argv;
    }
    if (id == 177) return argc == 0;
    if (id == 176) {
        if (!argc) return false;
        json_t *values = json_array();
        if (!values || json_object_set_new(args, "file_reservation_ids", values)) return false;
        for (int i = 0; i < argc; ++i) {
            if (!positive(argv[i], number) || json_array_append_new(values, json_integer(*number)))
                return false;
        }
        return true;
    }
    return argc == 1 && positive(argv[0], number) &&
           !json_object_set_new(args, "message_id", json_integer(*number));
}

static bool mail_preview(json_t *entry, json_t *body) {
    if (!json_is_string(body)) return false;
    const char *text = json_string_value(body);
    size_t length = json_string_length(body), end = 0;
    /* Jansson strings are valid UTF-8. Count code points, including embedded NULs. */
    for (unsigned points = 0; points < 320 && end < length; ++points) {
        ++end;
        while (end < length && ((unsigned char)text[end] & 0xc0) == 0x80) ++end;
    }
    return !json_object_set_new(entry, "body_md", json_stringn(text, end)) &&
           !json_object_set_new(entry, "truncated", json_boolean(end < length));
}

static json_t *mail_rows(int id, json_t *rows, long after, bool bodies) {
    if (!json_is_array(rows)) return NULL;
    json_t *result = json_array();
    size_t i;
    json_t *row;
    json_array_foreach(rows, i, row) {
        json_t *entry = NULL;
        if (id == 170) {
            json_int_t number = mail_number(row, "id");
            const char *from = mail_string(row, "from");
            json_t *subject = json_object_get(row, "subject");
            json_t *ack = json_object_get(row, "ack_required");
            if (number > 0 && from && json_is_string(subject) && json_is_boolean(ack)) {
                if (number <= after) continue;
                entry = json_pack("{s:I,s:s,s:O,s:O}", "id", number, "from", from, "subject", subject,
                                  "ack_required", ack);
                if (entry && bodies && !mail_preview(entry, json_object_get(row, "body_md"))) {
                    json_decref(entry);
                    entry = NULL;
                }
            }
        } else if (id == 175) {
            json_int_t number = mail_number(row, "id");
            const char *path = mail_string(row, "path_pattern");
            if (number > 0 && path) entry = json_pack("{s:I,s:s}", "id", number, "path", path);
        } else {
            const char *name = mail_string(row, "name");
            if (name) entry = json_string(name);
        }
        if (!entry || json_array_append_new(result, entry)) {
            json_decref(result);
            return NULL;
        }
    }
    return result;
}

/* Keep stdout atomic on a malformed page. A bad header must not hide the
 * IDs a caller can still read individually, or advance a peek cursor. */
static void mail_recover(json_t *rows, long after) {
    size_t i;
    json_t *row;
    json_array_foreach(rows, i, row) {
        json_int_t number = mail_number(row, "id");
        if (number > after) fprintf(stderr, "cops: recover with 171 %" JSON_INTEGER_FORMAT "\n", number);
    }
}

static json_t *mail_summary(int id, json_t *response, long requested, long after, bool bodies) {
    if (id == 170 || id == 177) {
        if (bodies && json_array_size(response) > (size_t)requested + (after != 0)) return NULL;
        return mail_rows(id, response, after, bodies);
    }
    if (id == 175) {
        json_t *conflicts = json_object_get(response, "conflicts");
        if (!json_is_array(conflicts)) return NULL;
        json_t *grants = mail_rows(id, json_object_get(response, "granted"), 0, false);
        return grants ? json_pack("{s:o,s:O}", "granted", grants, "conflicts", conflicts) : NULL;
    }
    if (id == 176) {
        json_int_t count = mail_number(response, "released");
        return count < 0 ? NULL : json_pack("{s:I}", "released", count);
    }
    json_int_t number = mail_number(response, "id");
    if (id == 173) {
        json_t *deliveries = json_object_get(response, "deliveries");
        if (json_array_size(deliveries) != 1) return NULL;
        number = mail_number(json_object_get(json_array_get(deliveries, 0), "payload"), "id");
    } else if (id == 174) {
        number = mail_number(response, "message_id");
        if (number != requested || !json_is_true(json_object_get(response, "acknowledged"))) return NULL;
    }
    return number > 0 ? json_pack("{s:I}", "id", number) : NULL;
}

/* Keep text rows one line even when the server returns tabs or line breaks. */
static void mail_column(const char *s) {
    for (; *s; ++s) {
        switch (*s) {
        case '\t': fputs("\\t", stdout); break;
        case '\r': fputs("\\r", stdout); break;
        case '\n': fputs("\\n", stdout); break;
        case '\\': fputs("\\\\", stdout); break;
        default:
            if ((unsigned char)*s < 32 || *s == 127) printf("\\x%02x", (unsigned char)*s);
            else putchar((unsigned char)*s);
        }
    }
}

static bool mail_print_reservation_ids(json_t *value, json_t *paths) {
    json_t *grants = json_object_get(value, "granted");
    if (json_array_size(json_object_get(value, "conflicts")) ||
        json_array_size(grants) != json_array_size(paths)) return false;
    size_t i;
    json_t *grant;
    json_array_foreach(grants, i, grant)
        if (!json_equal(json_object_get(grant, "path"), json_array_get(paths, i))) return false;
    json_array_foreach(grants, i, grant)
        printf("%s%" JSON_INTEGER_FORMAT, i ? " " : "", mail_number(grant, "id"));
    putchar('\n');
    return true;
}

static void mail_print_body(json_t *body) {
    const char *text = json_string_value(body);
    size_t len = json_string_length(body);
    fwrite(text, 1, len, stdout);
    if (!len || text[len - 1] != '\n') putchar('\n');
}

static void mail_event_column(json_t *value);

static void mail_print_subjects(json_t *rows) {
    size_t i;
    json_t *row;
    json_array_foreach(rows, i, row) {
        json_t *subject = json_object_get(row, "subject");
        bool ack = json_is_true(json_object_get(row, "ack_required"));
        json_t *next = json_array_get(rows, i + 1);
        printf("%" JSON_INTEGER_FORMAT, mail_number(row, "id"));
        if (next && ack == json_is_true(json_object_get(next, "ack_required")) &&
            json_equal(subject, json_object_get(next, "subject"))) {
            putchar(',');
            continue;
        }
        putchar('\t');
        mail_event_column(subject);
        fputs(ack ? "\tACK\n" : "\n", stdout);
    }
}

static int mail_print(int id, json_t *value, bool json) {
    json_t *rows = id == 175 ? json_object_get(value, "granted") : value;
    json_t *conflicts = json_object_get(value, "conflicts");
    size_t i;
    json_t *row;
    if (json) {
        if (json_dumpf(value, stdout, JSON_COMPACT)) return 2;
        putchar('\n');
    } else if (json_is_array(rows)) {
        json_array_foreach(rows, i, row) {
            if (id == 177) {
                mail_column(json_string_value(row));
            } else {
                printf("%" JSON_INTEGER_FORMAT "\t", mail_number(row, "id"));
                if (id == 175)
                    mail_column(mail_string(row, "path"));
                else {
                    mail_column(mail_string(row, "from"));
                    putchar('\t');
                    mail_event_column(json_object_get(row, "subject"));
                    if (json_is_true(json_object_get(row, "ack_required"))) fputs("\tACK", stdout);
                }
            }
            putchar('\n');
            json_t *body = json_object_get(row, "body_md");
            if (body) {
                mail_print_body(body);
                if (json_is_true(json_object_get(row, "truncated")))
                    printf("171 %" JSON_INTEGER_FORMAT "\n", mail_number(row, "id"));
            }
        }
        json_array_foreach(conflicts, i, row) {
            fputs("conflict ", stderr);
            json_dumpf(row, stderr, JSON_COMPACT | JSON_ENCODE_ANY);
            fputc('\n', stderr);
        }
    } else if (id == 171) {
        mail_print_body(json_object_get(value, "body_md"));
    } else {
        printf("%" JSON_INTEGER_FORMAT "\n", mail_number(value, id == 176 ? "released" : "id"));
    }
    return json_array_size(conflicts) ? 1 : 0;
}

static int mail_command(int id, int argc, char **argv, bool json, struct output *out) {
    (void)out; /* A buffer overflow in the outer dispatcher would retry a mutation. */
    static const char *const tools[] = {"fetch_inbox", NULL, "reply_message", "send_message",
                                        "acknowledge_message", "file_reservation_paths",
                                        "release_file_reservations", "list_agents"};
    if (id < 170 || id > 177) return DEFER;
    for (int i = 0; i < argc && strcmp(argv[i], "--"); ++i)
        if (!strcmp(argv[i], "--help") || !strcmp(argv[i], "-h")) return DEFER;
    const char *project, *agent;
    if (!mail_identity(&project, &agent)) return 2;
    json_t *args = json_pack("{s:s}", "project_key", project);
    const char *who = id == 172 || id == 173 ? "sender_name" : "agent_name";
    long number = 0, after = 0;
    bool ids_only = false, quiet = false;
    if (!args || (id != 177 && json_object_set_new(args, who, json_string(agent))) ||
        !mail_options(id, argc, argv, args, &number, &after, &ids_only, &quiet)) {
        json_decref(args);
        return DEFER;
    }
    json_t *result;
    bool more = false;
    bool bodies = json_is_true(json_object_get(args, "include_bodies"));
    if (id == 171)
        result = mail_read(args, project, agent, number);
    else {
        json_t *response = mail_tool(tools[id - 170], args);
        result = response ? mail_summary(id, response, number, after, bodies) : NULL;
        if (after && result) {
            /* One lookahead distinguishes an exactly full page from an overflow. */
            size_t size = json_array_size(response);
            if (size > (size_t)number + 1) {
                json_decref(result);
                result = NULL;
            } else if (size > (size_t)number &&
                       mail_number(json_array_get(response, (size_t)number), "id") > after) {
                more = true;
                json_array_remove(result, json_array_size(result) - 1);
            }
        }
        if (response && !result) {
            fputs("cops: unexpected Agent Mail response\n", stderr);
            if (id == 170) mail_recover(response, after);
        }
        json_decref(response);
    }
    if (!result) {
        if (id == 175) mail_outside_project(args);
        json_decref(args);
        return 2;
    }
    signal(SIGPIPE, SIG_IGN);
    int status = 0;
    if (quiet && !json)
        mail_print_subjects(result);
    else if (json || !ids_only || !mail_print_reservation_ids(result, json_object_get(args, "paths")))
        status = mail_print(id, result, json);
    json_decref(args);
    if (more) {
        fprintf(stderr, "unread page full; repeat 170 %s@%ld with a larger limit before advancing\n",
                bodies ? "-b " : quiet ? "-q " : "", after);
        status = 1;
    }
    json_decref(result);
    if (ferror(stdout) || fflush(stdout)) return errno == EPIPE ? 0 : 2;
    return status;
}
#endif
