/* Keep the order in which gh returned checks and jobs. Filter before
 * grouping so two runs separated by an omitted result can be combined. */
static json_t *action_filter(json_t *rows, const char *match, bool steps) {
    if (!json_is_array(rows)) return NULL;
    if (!match || !*match) return json_incref(rows);
    json_auto_t *selected = json_array();
    size_t i;
    json_t *row;
    json_array_foreach(rows, i, row) {
        const char *key = gh_string(row, steps ? "status" : "bucket");
        const char *conclusion = steps ? gh_string(row, "conclusion") : NULL;
        if (!key || (steps && !conclusion && !json_is_null(json_object_get(row, "conclusion")))) return NULL;
        if ((!strcmp(key, match) || (conclusion && !strcmp(conclusion, match))) &&
            json_array_append(selected, row)) return NULL;
    }
    return json_incref(selected);
}

static size_t action_group(json_t *rows, size_t i, const char *first, const char *second) {
    json_t *row = json_array_get(rows, i), *next;
    while ((next = json_array_get(rows, ++i)) &&
           json_equal(json_object_get(row, first), json_object_get(next, first)) &&
           (!second || json_equal(json_object_get(row, second), json_object_get(next, second)))) {}
    return i;
}

static bool action_header(struct output *out, json_t *row, const char *first, const char *second) {
    append(out, "[");
    if (!view_cell(out, json_object_get(row, first), false, true)) return false;
    append(out, "\t");
    if (!view_cell(out, json_object_get(row, second), false, true)) return false;
    append(out, "]\n");
    return !out->overflow;
}

static int action_checks(int id, json_t *doc, const char *match, struct output *out) {
    json_auto_t *checks = action_filter(doc, match, false);
    if (!checks) return DEFER;
    if (out->json) {
        append(out, "{\"rows\":[");
        size_t i;
        json_t *check;
        json_array_foreach(checks, i, check) {
            if (i) append(out, ",");
            if (id == 14) {
                if (!render_value(out, check, true, 0)) return DEFER;
            } else if (!view_row(out, check, "name,bucket,state", true)) return DEFER;
        }
        append(out, "]}\n");
        return 0;
    }
    for (size_t i = 0; i < json_array_size(checks);) {
        size_t end = action_group(checks, i, "bucket", "state");
        if (!action_header(out, json_array_get(checks, i), "bucket", "state")) return DEFER;
        while (i < end) {
            json_t *name = json_object_get(json_array_get(checks, i), "name");
            size_t j = i + 1;
            if (id == 14)
                while (j < end && json_equal(name, json_object_get(json_array_get(checks, j), "name"))) ++j;
            if (j > i + 1) append(out, "%zu\t", j - i);
            if (!view_cell(out, name, false, true)) return DEFER;
            append(out, "\n");
            i = j;
        }
    }
    return 0;
}

static int action_steps(json_t *doc, const char *match, struct output *out) {
    json_t *jobs = json_object_get(doc, "jobs");
    if (!json_is_array(jobs)) return DEFER;
    if (out->json) append(out, "{\"jobs\":[");
    size_t i, shown = 0;
    json_t *job;
    json_array_foreach(jobs, i, job) {
        json_t *list = json_object_get(job, "steps");
        json_auto_t *steps = !list || json_is_null(list) ? json_array() : action_filter(list, match, true);
        if (!steps) return DEFER;
        if (match && *match && !json_array_size(steps)) continue;
        if (out->json) append(out, "%s{\"name\":", shown++ ? "," : "");
        if (!view_cell(out, json_object_get(job, "name"), out->json, true)) return DEFER;
        append(out, out->json ? ",\"steps\":[" : "\n");
        for (size_t j = 0; j < json_array_size(steps);) {
            size_t end = out->json ? json_array_size(steps) : action_group(steps, j, "status", "conclusion");
            bool brief = !out->json && end - j >= 3;
            if (brief) {
                append(out, "\t");
                if (!action_header(out, json_array_get(steps, j), "status", "conclusion")) return DEFER;
            }
            const char *fields = brief ? "number,name" : "number,name,status,conclusion";
            for (; j < end; ++j) {
                if (!out->json) append(out, "\t");
                else if (j) append(out, ",");
                if (!view_row(out, json_array_get(steps, j), fields, out->json)) return DEFER;
            }
        }
        if (out->json) append(out, "]}");
    }
    if (out->json) append(out, "]}\n");
    return 0;
}

static int render_actions(int id, json_t *doc, const void *match, struct output *out) {
    if (id == 14 || id == 95) return action_checks(id, doc, match, out);
    if (id == 15) return action_steps(doc, match, out);
    if (!json_is_array(doc)) return DEFER;
    if (id == 82) {
        json_t *value = json_array_size(doc) ? json_object_get(json_array_get(doc, 0), "databaseId") : json_null();
        if (!json_is_integer(value) && !json_is_null(value)) return DEFER;
        if (out->json) append(out, "{\"databaseId\":");
        if (!view_cell(out, value, out->json, false)) return DEFER;
        if (out->json) append(out, "}\n");
        else if (!json_is_null(value)) append(out, "\n");
        return json_is_null(value) ? 1 : 0;
    }
    if (out->json) append(out, "{\"rows\":[");
    size_t i;
    json_t *run;
    json_array_foreach(doc, i, run) {
        if (out->json && i) append(out, ",");
        if (!view_row(out, run, "databaseId,status,conclusion", out->json)) return DEFER;
    }
    if (out->json) append(out, "]}\n");
    return 0;
}

/* gh run view also loads the run and its workflow before the jobs. An explicit
 * OWNER/REPO can go straight to the jobs endpoint. Each page stays an object,
 * with an empty conclusion as in gh's own export. */
static const char jobs_filter[] =
    "{jobs:[.jobs[] | {name,steps:[.steps[]? | {number,name,status,conclusion:(.conclusion // \"\")}]}]} | @json";

static int gh_actions(int id, int argc, char **argv, bool json, struct output *out) {
    const char *repo = NULL, *workflow = NULL, *branch = NULL, *commit = NULL, *match = NULL;
    bool checks = id == 14 || id == 95, list = id == 82 || id == 84;
    long number = 0, limit = id == 82 ? 1 : 20;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i], *s = NULL;
        if (!strcmp(arg, "--json")) json = true;
        else if ((s = numeric_option(argc, argv, &i, 'R', "--repo"))) repo = s;
        else if (list && (s = numeric_option(argc, argv, &i, 'b', "--branch"))) branch = s;
        else if (id == 84 && (s = numeric_option(argc, argv, &i, 'w', "--workflow"))) workflow = s;
        else if (id == 84 && (s = numeric_option(argc, argv, &i, 'c', "--commit"))) commit = s;
        else if (id == 84 && (s = numeric_option(argc, argv, &i, 'n', "--limit"))) {
            if (!positive(s, &limit)) return DEFER;
        } else if (*arg == '-' || !valid_utf8(arg)) return DEFER;
        else if (id == 82 && !workflow) workflow = arg;
        else if (!list && !number) {
            if (!positive(arg, &number)) return DEFER;
        } else if ((id == 14 || id == 15) && !match) match = arg;
        else return DEFER;
        if (s && (!*s || *s == '-' || !valid_utf8(s))) return DEFER;
    }
    if ((!list && !number) || (id == 82 && !workflow)) return DEFER;
    if (id == 14 && match && strcmp(match, "pass") && strcmp(match, "fail") && strcmp(match, "pending") &&
        strcmp(match, "skipping") && strcmp(match, "cancel")) return DEFER;
    if (id == 15 && repo && gh_api_repo(repo)) {
        struct output endpoint = {0};
        append(&endpoint, "repos/%s/actions/runs/%ld/jobs", repo, number);
        if (endpoint.overflow) return DEFER;
        const char *api[] = {"gh", "api", endpoint.bytes, "--paginate", "--jq", jobs_filter, NULL};
        return gh_request(id, argc, argv, json, out, api, render_actions, match);
    }
    char digits[32];
    snprintf(digits, sizeof(digits), "%ld", list ? limit : number);
    const char *cmd[18] = {"gh", checks ? "pr" : "run", checks ? "checks" : list ? "list" : "view"};
    size_t n = 3;
    if (list) {
        if (id == 82) { cmd[n++] = "--workflow"; cmd[n++] = workflow; }
        cmd[n++] = "--limit";
        cmd[n++] = digits;
        if (id == 84 && workflow) { cmd[n++] = "--workflow"; cmd[n++] = workflow; }
        if (branch) { cmd[n++] = "--branch"; cmd[n++] = branch; }
        if (commit) { cmd[n++] = "--commit"; cmd[n++] = commit; }
    } else cmd[n++] = digits;
    if (repo && !checks) { cmd[n++] = "-R"; cmd[n++] = repo; }
    cmd[n++] = "--json";
    cmd[n++] = checks ? "name,bucket,state" : id == 15 ? "jobs" :
               id == 82 ? "databaseId" : "databaseId,status,conclusion";
    if (repo && checks) { cmd[n++] = "-R"; cmd[n++] = repo; }
    return gh_request(id, argc, argv, json, out, cmd, render_actions, match);
}
