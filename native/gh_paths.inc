/* Keep API page order and report the file cap even after filtering. */
static int render_gh_paths(int id, json_t *doc, const void *options, struct output *out) {
    if (!json_is_array(doc)) return DEFER;
    bool limited = json_array_size(doc) >= 3000;
    size_t i;
    json_t *value;
    if (id == 12) {
        OUTPUT_BUFFER(paths);
        json_array_foreach(doc, i, value) {
            const char *path = json_string_value(value);
            if (!path || !*path || strlen(path) != json_string_length(value)) return DEFER;
            append_bytes(&paths, path, json_string_length(value) + 1);
        }
        if (paths.overflow) return DEFER;
        return tree_page(paths.large ? paths.large : paths.bytes, paths.size, options, limited, out);
    }
    if (out->json) append(out, "{\"paths\":[");
    json_array_foreach(doc, i, value) {
        if (out->json && i) append(out, ",");
        const char *path = json_string_value(value);
        if (!path || !*path || strlen(path) != json_string_length(value) ||
            !view_cell(out, value, out->json, true)) return DEFER;
        if (!out->json) append(out, "\n");
    }
    if (out->json) append(out, "]");
    if (limited) append(out, out->json ? ",\"possibly_incomplete\":true" : "[GitHub file limit reached]\n");
    if (out->json) append(out, "}\n");
    return 0;
}

static int render_pr_count(int id, json_t *doc, const void *options, struct output *out) {
    (void)id;
    (void)options;
    if (!json_is_integer(doc) || json_integer_value(doc) < 0) return DEFER;
    json_int_t count = json_integer_value(doc);
    if (out->json) append(out, "{\"paths\":[],\"total\":%" JSON_INTEGER_FORMAT "}\n", count);
    else append(out, "%" JSON_INTEGER_FORMAT " path%s\n", count, count == 1 ? "" : "s");
    return 0;
}

static int gh_paths(int id, int argc, char **argv, bool json, struct output *out) {
    struct tree_options o = {.limit = 40};
    const char *repo = NULL, *src = NULL;
    bool rest = false;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i], *value;
        if (id == 12) {
            int option = tree_option(&o, argc, argv, &i);
            if (option < 0) return DEFER;
            if (option) continue;
        }
        if (!strcmp(arg, "--json")) json = true;
        else if (id != 60 && !strcmp(arg, "--use-rest")) rest = true;
        else if ((value = numeric_option(argc, argv, &i, 'R', "--repo"))) {
            if (*value == '-') return DEFER;
            repo = value;
        } else if (*arg == '-' || !valid_utf8(arg)) return DEFER;
        else if (!src) src = arg;
        else if (id == 12 && !o.match) o.match = arg;
        else return DEFER;
    }
    if (!src || !gh_api_repo(repo)) return DEFER;
    bool commit = id == 60 || (id == 12 && *src == '@');
    struct output endpoint = {0};
    append(&endpoint, "repos/%s/", repo ? repo : "{owner}/{repo}");
    if (commit) {
        if (id == 12) ++src;
        if (!*src || !strcmp(src, ".") || !strcmp(src, "..")) return DEFER;
        append(&endpoint, "commits/");
        gh_encode(&endpoint, src, strlen(src), false);
    } else {
        long number;
        if (strlen(src) > 32 || !positive(src, &number)) return DEFER;
        if (!rest && number <= INT32_MAX) {
            char owner[512] = "owner={owner}", name[512] = "repo={repo}", num[40];
            const char *mode = repo ? "-f" : "-F";
            if (repo) {
                if (strlen(repo) + 7 >= sizeof(owner)) return DEFER;
                const char *slash = strchr(repo, '/');
                snprintf(owner, sizeof(owner), "owner=%.*s", (int)(slash - repo), repo);
                snprintf(name, sizeof(name), "repo=%s", slash + 1);
            }
            snprintf(num, sizeof(num), "number=%ld", number);
            if (id == 12 && o.paged && !o.limit && (!o.match || !*o.match)) {
                const char *cmd[] = {"gh", "api", "graphql", "-f", GH_PR_COUNT_QUERY, mode, owner,
                                     mode, name, "-F", num, "--jq", GH_PR_COUNT_FILTER, NULL};
                return gh_request(id, argc, argv, json, out, cmd, render_pr_count, NULL);
            }
            const char *cmd[] = {"gh", "api", "--paginate", "graphql", "-f", GH_PR_PATHS_QUERY,
                                 mode, owner, mode, name, "-F", num, "--jq", GH_PR_PATHS_FILTER, NULL};
            return gh_request(id, argc, argv, json, out, cmd, render_gh_paths, &o);
        }
        append(&endpoint, "pulls/%ld/files", number);
    }
    append(&endpoint, "?per_page=100");
    if (endpoint.overflow) return DEFER;
    const char *filter = commit ? "[.files[].filename] | @json" : "[.[].filename] | @json";
    const char *cmd[] = {"gh", "api", "--paginate", endpoint.bytes, "--jq", filter, NULL};
    return gh_request(id, argc, argv, json, out, cmd, render_gh_paths, &o);
}
