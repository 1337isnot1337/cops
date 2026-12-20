/* The query strings are generated from the Python handlers. All variants
 * use a single request, including a comment tail with the total count. */
struct comment_options {
    const char *repo;
    long chars;
    bool count, url, brief;
};

static const char *gh_string(json_t *row, const char *key) {
    json_t *v = json_object_get(row, key);
    const char *s = json_string_value(v);
    return s && strlen(s) == json_string_length(v) ? s : NULL;
}

static bool clip_comment(json_t *row, long chars) {
    const char *body = gh_string(row, "body");
    if (!body) return false;
    if (!chars) return true;
    size_t keep = prefix_bytes(body, (size_t)chars);
    bool clipped = body[keep] != 0;
    if (clipped && json_object_set_new(row, "body", json_stringn(body, keep))) return false;
    return !json_object_set_new(row, "body_truncated", json_boolean(clipped));
}

static int comment_rows(json_t *nodes, json_t *total, const struct comment_options *o, struct output *out) {
    if (!json_is_array(nodes) || (o->count && !json_is_integer(total))) return DEFER;
    if (out->json) append(out, "{");
    if (o->count) {
        append(out, out->json ? "\"total\":%" JSON_INTEGER_FORMAT "," : "%" JSON_INTEGER_FORMAT " comments\n",
               json_integer_value(total));
    }
    if (out->json) append(out, "\"rows\":[");
    size_t i;
    json_t *node;
    json_array_foreach(nodes, i, node) {
        json_t *author = json_object_get(node, "author");
        if (!json_is_object(author) && !json_is_null(author)) return DEFER;
        json_t *login = json_object_get(author, "login");
        if (login && !json_is_null(login) && !json_is_string(login)) return DEFER;
        const char *created = gh_string(node, "createdAt");
        if (!created) return DEFER;
        json_auto_t *row = json_pack("{s:s,s:O}", "createdAt", created, "author", login ? login : json_null());
        if (!row || (o->url && (!gh_string(node, "url") || json_object_set(row, "url", json_object_get(node, "url")))) ||
            json_object_set(row, "body", json_object_get(node, "body")) || !clip_comment(row, o->chars)) return DEFER;
        if (out->json) {
            if (i) append(out, ",");
            if (!render_value(out, row, true, 0)) return DEFER;
        } else {
            if (!view_row(out, row, o->url ? "createdAt,author,url,body" : "createdAt,author,body", false)) return DEFER;
            if (json_is_true(json_object_get(row, "body_truncated"))) {
                --out->size;
                append(out, "…\n");
            }
        }
    }
    if (out->json) append(out, "]}\n");
    return 0;
}

static int inspect_issue(json_t *issue, json_t *nodes, json_t *total,
                         const struct comment_options *o, struct output *out) {
    if (!json_is_array(nodes) || !json_is_integer(total)) return DEFER;
    if (!clip_comment(issue, o->chars)) return DEFER;
    if (!out->json) {
        json_t *number = json_object_get(issue, "number");
        const char *title = gh_string(issue, "title"), *url = gh_string(issue, "url");
        const char *state = gh_string(issue, "state"), *body = gh_string(issue, "body");
        if (!title || !url || !state || !json_is_integer(number)) return DEFER;
        append(out, "#%" JSON_INTEGER_FORMAT " %s [%s]%s%s\n", json_integer_value(number), title, state,
               o->brief ? "" : "  ", o->brief ? "" : url);
        if (*body) append(out, "%s%s\n", body, json_is_true(json_object_get(issue, "body_truncated")) ? "…" : "");
        append(out, o->brief ? "comments %zu/%" JSON_INTEGER_FORMAT "\n" : "Newest comments (%zu of %" JSON_INTEGER_FORMAT ")\n",
               json_array_size(nodes), json_integer_value(total));
    }
    size_t i;
    json_t *node;
    json_array_foreach(nodes, i, node) {
        if (!clip_comment(node, o->chars)) return DEFER;
        if (out->json) continue;
        json_t *author = json_object_get(node, "author");
        const char *login = gh_string(author, "login");
        if (!login && !json_is_null(author) && (!json_is_object(author) || json_object_get(author, "login"))) return DEFER;
        const char *created = gh_string(node, "createdAt"), *url = gh_string(node, "url");
        if (!created || !url) return DEFER;
        append(out, "%s  %s%s%s\n%s%s\n", created, login ? login : "[deleted]",
               o->brief ? "" : "  ", o->brief ? "" : url, gh_string(node, "body"),
               json_is_true(json_object_get(node, "body_truncated")) ? "…" : "");
    }
    if (out->json) {
        if (json_object_set(issue, "comments_total", total) || json_object_set(issue, "comments", nodes) ||
            !render_value(out, issue, true, 0)) return DEFER;
        append(out, "\n");
    }
    return 0;
}

static int render_comments(int id, json_t *doc, const void *options, struct output *out) {
    const struct comment_options *o = options;
    if (json_object_get(doc, "errors")) return DEFER;
    json_t *issue = select_value(doc, "data.repository.issue");
    json_t *comments = json_object_get(issue, "comments");
    json_t *nodes = json_object_get(comments, "nodes"), *total = json_object_get(comments, "totalCount");
    if (id == 76) return comment_rows(nodes, total, o, out);
    if (id == 79) {
        if (out->json) {
            const char *repo = o->repo ? o->repo : gh_string(select_value(doc, "data.repository"), "nameWithOwner");
            if (json_object_set_new(issue, "repository", repo ? json_string(repo) : json_null())) return DEFER;
        }
        return inspect_issue(issue, nodes, total, o, out);
    }
    const char *key = o->count ? "count" : o->url ? "url" : "body";
    json_t *value = total;
    if (!o->count) {
        if (!json_is_array(nodes)) return DEFER;
        value = json_array_size(nodes) ? json_object_get(json_array_get(nodes, 0), key) : json_null();
    }
    if (out->json) append(out, "{\"%s\":", key);
    if (!view_cell(out, value, out->json, false)) return DEFER;
    if (out->json) append(out, "}\n");
    else if (!json_is_null(value)) append(out, "\n");
    return json_is_null(value) ? 1 : 0;
}

static int issue_comments(int id, int argc, char **argv, bool json, struct output *out) {
    const bool inspect = id == 79, tail = inspect || id == 76;
    struct comment_options o = {.url = id == 150, .count = id == 151, .chars = inspect ? 1000 : 0};
    long number = 0, last = 3;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i], *value;
        if (!strcmp(arg, "--json")) {
            json = true;
        } else if (!inspect && (value = numeric_option(argc, argv, &i, 'R', "--repo"))) {
            if (!*value || *value == '-') return DEFER;
            o.repo = value;
        } else if (tail && (value = numeric_option(argc, argv, &i, 'n', inspect ? "--last" : "--limit"))) {
            if (inspect && !strcmp(value, "0")) last = 0;
            else if (!positive(value, &last) || last > 100) return DEFER;
        } else if (tail && (value = numeric_option(argc, argv, &i, 'm', "--chars"))) {
            if (!positive(value, &o.chars)) return DEFER;
        } else if (inspect && (!strcmp(arg, "-q") || !strcmp(arg, "--brief"))) {
            o.brief = true;
        } else if (!inspect && !strcmp(arg, "--count")) {
            o.count = true;
        } else if (!inspect && !strcmp(arg, "--url")) {
            o.url = true;
        } else if (id == 76 && arg[0] == '-' && arg[1] && !arg[1 + strspn(arg + 1, "cu")]) {
            o.count |= strchr(arg, 'c') != NULL;
            o.url |= strchr(arg, 'u') != NULL;
        } else if (inspect && !o.repo && !number && *arg != '-' && strchr(arg, '/')) {
            o.repo = arg;
        } else if (number || !positive(arg, &number)) return DEFER;
    }
    if (!number || (!tail && o.count && o.url)) return DEFER;
    const char *mode = "-F";
    char owner[512] = "owner={owner}", repo[512] = "repo={repo}", num[40], limit[24];
    if (o.repo) {
        const char *slash = strchr(o.repo, '/');
        if (!slash || slash == o.repo || !slash[1] || strchr(slash + 1, '/') ||
            strlen(o.repo) + 7 >= sizeof(owner) || !valid_utf8(o.repo)) return DEFER;
        snprintf(owner, sizeof(owner), "owner=%.*s", (int)(slash - o.repo), o.repo);
        snprintf(repo, sizeof(repo), "repo=%s", slash + 1);
        mode = "-f";
    }
    static const char *const recent[] = {GH_RECENT_QUERIES}, *const single[] = {GH_LAST_QUERIES};
    const char *query = inspect ? GH_ISSUE_QUERY : tail ? recent[o.count + 2 * o.url] : single[o.count ? 2 : o.url];
    snprintf(num, sizeof(num), "number=%ld", number);
    snprintf(limit, sizeof(limit), "last=%ld", last);
    const char *cmd[] = {"gh", "api", "graphql", "-f", query, mode, owner, mode, repo, "-F", num,
                         tail ? "-F" : NULL, limit, NULL};
    return gh_request(id, argc, argv, json, out, cmd, render_comments, &o);
}
