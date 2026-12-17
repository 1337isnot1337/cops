/* List projections keep the service order. Filtered workflows use all
 * pages and apply the requested limit only after matching names. */
struct gh_list_options {
    const char *fields, *match;
    long limit;
};

static int gh_list_rows(int id, json_t *doc, const void *options, struct output *out) {
    const struct gh_list_options *o = options;
    json_t *rows = id == 94 ? json_object_get(doc, "reviews") : doc;
    if (!json_is_array(rows)) return DEFER;
    if (out->json) append(out, "{\"rows\":[");
    const char *group = NULL;
    size_t i, shown = 0;
    json_t *row;
    json_array_foreach(rows, i, row) {
        const char *fields = o->fields;
        json_auto_t *review = NULL;
        if (id == 16 || id == 66) {
            if (o->match) {
                const char *name = gh_string(row, "name");
                if (!name || !passage_simple(name)) return DEFER;
                if (!strcasestr(name, o->match)) continue;
                if (shown == (size_t)o->limit) break;
            }
            if (!out->json) {
                const char *state = gh_string(row, "state");
                if (!state) return DEFER;
                if (!group || strcmp(group, state)) {
                    append(out, "[");
                    if (!view_cell(out, json_object_get(row, "state"), false, true)) return DEFER;
                    append(out, "]\n");
                    group = state;
                }
                fields = "id,name";
            }
        } else if (id == 94) {
            json_t *author = json_object_get(row, "author"), *login = json_object_get(author, "login");
            if (!json_is_null(author) && !json_is_object(author)) return DEFER;
            review = json_pack("{s:O,s:O,s:O}", "author", login ? login : json_null(),
                               "state", json_object_get(row, "state"), "submittedAt", json_object_get(row, "submittedAt"));
            if (!review) return DEFER;
            row = review;
        }
        if (out->json && shown) append(out, ",");
        if (!view_row(out, row, fields, out->json)) return DEFER;
        ++shown;
    }
    if (out->json) append(out, "]}\n");
    return 0;
}

static int gh_list(int id, int argc, char **argv, bool json, struct output *out) {
    bool workflow = id == 16 || id == 66, search = id == 77 || id == 97;
    const char *repo = NULL, *word = NULL, *state = id == 97 ? "open" : "all";
    struct gh_list_options o = {.limit = workflow ? 50 : 30};
    bool show_state = false;
    for (int i = 0; i < argc; ++i) {
        const char *s = argv[i], *arg;
        if (!strcmp(s, "--json")) json = true;
        else if ((arg = numeric_option(argc, argv, &i, 'R', "--repo"))) {
            if (!*arg || *arg == '-' || !valid_utf8(arg)) return DEFER;
            repo = arg;
        } else if (id != 94 && (arg = numeric_option(argc, argv, &i, 'n', "--limit"))) {
            if (!positive(arg, &o.limit)) return DEFER;
        } else if (search && !strcmp(s, "--show-state")) show_state = true;
        else if (search && !strncmp(s, "--state=", 8)) state = s + 8;
        else if (search && !strcmp(s, "--state") && i + 1 < argc) state = argv[++i];
        else if (id == 66 || *s == '-' || word || !valid_utf8(s)) return DEFER;
        else word = s;
    }
    char number[32], count[32];
    snprintf(count, sizeof(count), "%ld", o.limit);
    const char *cmd[16] = {"gh"};
    size_t n = 1;
    if (workflow) {
        o.fields = "id,name,state";
        if (word && *word) {
            if (!ascii(word) || !gh_api_repo(repo)) return DEFER;
            o.match = word;
            struct output endpoint = {0};
            append(&endpoint, "repos/%s/actions/workflows?per_page=100", repo ? repo : "{owner}/{repo}");
            if (endpoint.overflow) return DEFER;
            const char *api[] = {"gh", "api", "--paginate", endpoint.bytes, "--jq",
                                 "[.workflows[] | {id,name,state}] | @json", NULL};
            return gh_request(id, argc, argv, json, out, api, gh_list_rows, &o);
        }
        cmd[n++] = "workflow";
        cmd[n++] = "list";
        cmd[n++] = "--all";
    } else if (id == 94) {
        long value;
        if (!word || strlen(word) > 32 || !positive(word, &value)) return DEFER;
        snprintf(number, sizeof(number), "%ld", value);
        o.fields = "author,state,submittedAt";
        cmd[n++] = "pr";
        cmd[n++] = "view";
        cmd[n++] = number;
    } else {
        if (strcmp(state, "all") && strcmp(state, "open") && strcmp(state, "closed") &&
            (id != 97 || strcmp(state, "merged"))) return DEFER;
        o.fields = show_state || id == 96 ? "number,state,title" : "number,title";
        cmd[n++] = id == 77 ? "issue" : "pr";
        cmd[n++] = "list";
        if (id == 96) {
            if (!word) return DEFER;
            cmd[n++] = "--head";
            cmd[n++] = word;
        }
        cmd[n++] = "--state";
        cmd[n++] = state;
    }
    if (id != 94) {
        cmd[n++] = "--limit";
        cmd[n++] = count;
        if (search && word && *word) {
            cmd[n++] = "--search";
            cmd[n++] = word;
        }
    }
    if (repo) {
        cmd[n++] = "-R";
        cmd[n++] = repo;
    }
    cmd[n++] = "--json";
    cmd[n] = id == 94 ? "reviews" : o.fields;
    return gh_request(id, argc, argv, json, out, cmd, gh_list_rows, &o);
}

static int gh_body_lines(json_t *body, const char *match, struct output *out) {
    const char *text = json_string_value(body);
    if (!text || strlen(text) != json_string_length(body)) return DEFER;
    size_t n = json_string_length(body), line = 0, hits = 0;
    char *copy = n ? strdup(text) : NULL, *rest = copy;
    if (n && !copy) return DEFER;
    if (n && copy[n - 1] == '\n') copy[n - 1] = 0;
    if (out->json) append(out, "{\"matches\":[");
    while (rest && !out->overflow) {
        char *s = strsep(&rest, "\n");
        ++line;
        if (!strstr(s, match)) continue;
        if (out->json) {
            append(out, "%s{\"line\":%zu,\"text\":", hits ? "," : "", line);
            write_json_string(out, s);
            append(out, "}");
        } else append(out, "%zu:%s\n", line, s);
        ++hits;
    }
    free(copy);
    if (out->json) append(out, "]}\n");
    return hits ? 0 : 1;
}

static int gh_scalar_value(int id, json_t *doc, const void *match, struct output *out) {
    if (id == 17 && match) return gh_body_lines(doc, match, out);
    const char *field = "body";
    json_t *value = doc;
    if (id == 63) {
        field = "defaultBranch";
        json_t *branch = json_object_get(doc, "defaultBranchRef");
        if (!json_is_object(branch) && !json_is_null(branch)) return DEFER;
        value = json_object_get(branch, "name");
        if (!value) value = json_null();
    } else if (id == 64) {
        field = "nameWithOwner";
        value = json_object_get(doc, field);
    }
    if (out->json) append(out, "{\"%s\":", field);
    if (!view_cell(out, value, out->json, false)) return DEFER;
    if (out->json) append(out, "}\n");
    else if (!json_is_null(value)) append(out, "\n");
    return json_is_null(value) ? 1 : 0;
}

static int gh_scalar(int id, int argc, char **argv, bool json, struct output *out) {
    const char *repo = NULL, *match = NULL;
    bool body = id == 17 || id == 65;
    long number = 0;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i], *s;
        if (!strcmp(arg, "--json")) json = true;
        else if ((s = numeric_option(argc, argv, &i, 'R', "--repo"))) {
            if (*s == '-') return DEFER;
            repo = s;
        } else if (*arg == '-' || !body || !valid_utf8(arg)) return DEFER;
        else if (!number) {
            if (strlen(arg) > 32 || !positive(arg, &number)) return DEFER;
        } else if (id == 17 && !match) match = arg;
        else return DEFER;
    }
    if (!gh_api_repo(repo)) return DEFER;
    if (body) {
        if (!number) return DEFER;
        struct output endpoint = {0};
        append(&endpoint, "repos/%s/issues/%s%ld", repo ? repo : "{owner}/{repo}", id == 65 ? "comments/" : "", number);
        if (endpoint.overflow) return DEFER;
        const char *api[] = {"gh", "api", endpoint.bytes, "--jq",
                             id == 65 ? ".body | @json" : "(.body // \"\") | @json", NULL};
        return gh_request(id, argc, argv, json, out, api, gh_scalar_value, match);
    }
    const char *cmd[] = {"gh", "repo", "view", "--json", id == 63 ? "defaultBranchRef" : "nameWithOwner",
                         repo ? "--" : NULL, repo, NULL};
    return gh_request(id, argc, argv, json, out, cmd, gh_scalar_value, NULL);
}

struct rate_options {
    const char *resources[32];
    size_t n;
    bool remaining;
};

static int gh_resources(int id, json_t *doc, const void *options, struct output *out) {
    (void)id;
    const struct rate_options *o = options;
    json_t *data = json_object_get(doc, "resources");
    json_auto_t *rows = json_object();
    for (size_t i = 0; i < o->n; ++i) {
        json_t *v = json_object_get(data, o->resources[i]);
        if (!json_is_object(v)) return DEFER;
        if (o->remaining) v = json_object_get(v, "remaining");
        if (!v || json_object_set(rows, o->resources[i], v)) return DEFER;
    }
    if (out->json) {
        append(out, "{\"resources\":");
        if (!render_value(out, rows, true, 0)) return DEFER;
        append(out, "}\n");
        return 0;
    }
    if (!o->remaining) append(out, "resource\tremaining\tlimit\tused\treset\n");
    const char *name;
    json_t *row;
    json_object_foreach(rows, name, row) {
        if (o->remaining) {
            if (!json_is_integer(row)) return DEFER;
            if (json_object_size(rows) > 1) append(out, "%s\t", name);
            append(out, "%" JSON_INTEGER_FORMAT "\n", json_integer_value(row));
        } else {
            static const char *const columns[] = {"remaining", "limit", "used", "reset"};
            append(out, "%s", name);
            for (size_t i = 0; i < COUNT(columns); ++i) {
                json_t *v = json_object_get(row, columns[i]);
                append(out, "\t");
                if (v && ((!json_is_integer(v) && !json_is_string(v)) || !view_cell(out, v, false, false))) return DEFER;
            }
            append(out, "\n");
        }
    }
    return 0;
}

static int gh_rate(int id, int argc, char **argv, bool json, struct output *out) {
    struct rate_options o = {.resources = {"core", "search", "graphql"}};
    bool done = false;
    for (int i = 0; i < argc; ++i) {
        if (*argv[i] == '-' && o.n) done = true;
        if (!strcmp(argv[i], "--remaining")) o.remaining = true;
        else if (!strcmp(argv[i], "--json")) json = true;
        else if (*argv[i] == '-' || done || o.n == COUNT(o.resources) || !valid_utf8(argv[i])) return DEFER;
        else o.resources[o.n++] = argv[i];
    }
    if (!o.n) o.n = 3;
    const char *cmd[] = {"gh", "api", "rate_limit", NULL};
    return gh_request(id, argc, argv, json, out, cmd, gh_resources, &o);
}
