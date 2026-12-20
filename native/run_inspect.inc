/* Pin the latest matching run once. All polls share its deadline and only
 * retain the last visible summary. Saving full responses uses Python. */
struct run_options {
    int id, argc;
    char **argv;
    const char *repo, *workflow, *branch, *commit;
    char number[32];
    size_t limit;
    bool brief, json;
    double timeout, interval, deadline;
};

static int run_rank(const char *state) {
    static const struct { const char *name; int rank; } ranks[] = {GH_RUN_PRIORITY};
    for (size_t i = 0; i < COUNT(ranks); ++i)
        if (!strcmp(state, ranks[i].name)) return ranks[i].rank;
    return 0;
}

static const char *run_state(json_t *job) {
    const char *end = gh_string(job, "conclusion");
    if (!end && json_object_get(job, "conclusion") && !json_is_null(json_object_get(job, "conclusion")))
        return NULL;
    return end && *end ? end : gh_string(job, "status");
}

static bool show_run_step(const char *status, const char *end) {
    return !strcmp(status, "in_progress") || (end && *end && run_rank(end) != 3);
}

#ifdef COPS_YYJSON
/* Most of a large run response is step history. Project one input batch
 * at a time and keep steps only for jobs that can make the requested page. */
struct run_page {
    json_t *result;
    const struct run_options *options;
    size_t seen[4];
};

/* Most steps are successful. Discard them in the source buffer before
 * allocating objects for their names, timestamps and other metadata. */
static json_t *project_steps(yyjson_val *steps) {
    if (!yyjson_is_arr(steps)) return NULL;
    json_auto_t *kept = json_array();
    if (!kept) return NULL;
    size_t i, n;
    yyjson_val *step;
    yyjson_arr_foreach(steps, i, n, step) {
        yyjson_val *state = projected_path(step, "status"), *result = projected_path(step, "conclusion");
        const char *status = yyjson_get_str(state), *end = yyjson_get_str(result);
        if (!status || strlen(status) != yyjson_get_len(state) ||
            (result && !yyjson_is_null(result) && (!end || strlen(end) != yyjson_get_len(result)))) return NULL;
        if (show_run_step(status, end) && json_array_append_new(kept, projected_value(step))) return NULL;
    }
    return json_incref(kept);
}

static bool run_batch(void *context, struct array_part *part) {
    struct run_page *page = context;
    const struct run_options *o = page->options;
    const char *key = yyjson_get_str(part->key);
    if (!key || strlen(key) != yyjson_get_len(part->key)) return false;
    yyjson_val *v = yyjson_doc_get_root(part->doc);
    if (strcmp(key, "jobs"))
        return part->last && !part->offset && !json_object_set_new(page->result, key, projected_value(v));
    if (!yyjson_is_arr(v)) return false;
    if (!part->offset) {
        memset(page->seen, 0, sizeof(page->seen));
        if (json_object_set_new(page->result, key, json_array())) return false;
    }
    json_t *jobs = json_object_get(page->result, key);
    size_t i, n;
    yyjson_val *item;
    yyjson_arr_foreach(v, i, n, item) {
        static const char *const fields[] = {"name", "status", "conclusion", "databaseId", "url"};
        if (!yyjson_is_obj(item)) return false;
        json_auto_t *row = json_object();
        if (!row) return false;
        for (size_t j = 0; j < (o ? COUNT(fields) : 3); ++j) {
            yyjson_val *value = projected_path(item, fields[j]);
            if (value && json_object_set_new(row, fields[j], projected_value(value))) return false;
        }
        if (o) {
            const char *state = run_state(row);
            if (!state) return false;
            int rank = run_rank(state);
            if ((!o->brief || rank < 2) && page->seen[rank]++ < o->limit) {
                yyjson_val *steps = projected_path(item, "steps");
                if (steps && json_object_set_new(row, "steps", project_steps(steps))) return false;
            }
        }
        if (json_array_append(jobs, row)) return false;
    }
    return true;
}

static json_t *project_run(int fd, int id, const void *options) {
    if (id != 85 && id != 83 && !(id == 68 && ((const struct view_selection *)options)->job_rows)) return NULL;
    struct stat st;
    if (fstat(fd, &st) || st.st_size < ARRAY_MIN_BYTES || st.st_size > 32 * 1024 * 1024) return NULL;
    struct run_page page = {.result = json_object(), .options = id == 85 ? options : NULL};
    if (page.result && array_scan((struct document_input){fd, (size_t)st.st_size}, run_batch, &page))
        return page.result;
    json_decref(page.result);
    return NULL;
}
#endif

static bool run_job(json_t *list, json_t *job, const char *state, bool brief) {
    json_auto_t *row = json_pack("{s:O,s:s,s:s}", "id", json_object_get(job, "databaseId"),
                                 "name", gh_string(job, "name"), "state", state);
    json_t *url = json_object_get(job, "url"), *steps = json_object_get(job, "steps");
    if (!row || (steps && !json_is_array(steps))) return false;
    if (!brief && json_object_set(row, "url", url ? url : json_null())) return false;
    json_auto_t *details = json_array();
    if (!details) return false;
    size_t i;
    json_t *step;
    json_array_foreach(steps, i, step) {
        const char *status = gh_string(step, "status"), *end = gh_string(step, "conclusion");
        if (!status || (!end && json_object_get(step, "conclusion") &&
                        !json_is_null(json_object_get(step, "conclusion")))) return false;
        if (!show_run_step(status, end)) continue;
        if (json_array_append_new(details, json_pack("{s:s,s:s}", "name", gh_string(step, "name"),
                                                   "state", end && *end ? end : status))) return false;
    }
    return !json_object_set(row, "steps", details) && !json_array_append(list, row);
}

static int run_text(const struct run_options *o, json_t *doc, json_t *totals, json_t *jobs,
                    size_t more, json_t *previous, struct output *out) {
    const char *state = run_state(doc);
    json_int_t attempt = json_integer_value(json_object_get(doc, "attempt"));
    if (!state || !py_printable(state) || strchr(state, '\\')) return DEFER;
    if (o->brief) {
        append(out, "%s.%" JSON_INTEGER_FORMAT "\t%s", o->number, attempt, state);
        const char *key;
        json_t *value;
        size_t count = 0;
        json_object_foreach(totals, key, value)
            append(out, "%c%s=%" JSON_INTEGER_FORMAT, count++ ? ' ' : '\t', key, json_integer_value(value));
        append(out, "\n");
    } else {
        const char *workflow = gh_string(doc, "workflowName"), *branch = gh_string(doc, "headBranch");
        const char *sha = gh_string(doc, "headSha"), *url = gh_string(doc, "url");
        if (!workflow || !branch || !sha || !url) return DEFER;
        append(out, "Run %s attempt %" JSON_INTEGER_FORMAT "  %s  %s\n%s  %s  %s\nJobs ",
               o->number, attempt, workflow, state, branch, sha, url);
        if (!render_value(out, totals, false, 0)) return DEFER;
        append(out, "\n");
    }
    json_t *old = NULL;
    if (o->brief && previous && json_integer_value(json_object_get(previous, "attempt")) == attempt)
        old = json_object_get(previous, "jobs");
    size_t i, j;
    json_t *job, *step;
    json_array_foreach(jobs, i, job) {
        if (o->brief) {
            /* Match the last row for this id in the preceding visible page. */
            size_t k = json_array_size(old);
            while (k && !json_equal(json_object_get(job, "id"),
                                    json_object_get(json_array_get(old, k - 1), "id"))) --k;
            if (k && json_equal(job, json_array_get(old, k - 1))) continue;
            append(out, "%s\t", gh_string(job, "state"));
            if (!view_cell(out, json_object_get(job, "id"), false, true)) return DEFER;
            append(out, "\t");
            if (!view_cell(out, json_object_get(job, "name"), false, true)) return DEFER;
        } else append(out, "  %s  %s", gh_string(job, "state"), gh_string(job, "name"));
        json_array_foreach(json_object_get(job, "steps"), j, step) {
            append(out, "%s", o->brief ? "\t" : j ? ", " : " — ");
            if (!view_cell(out, json_object_get(step, "name"), false, o->brief)) return DEFER;
            append(out, " (");
            if (!view_cell(out, json_object_get(step, "state"), false, o->brief)) return DEFER;
            append(out, ")");
        }
        append(out, "\n");
    }
    if (more && o->brief) append(out, "+%zu\n", more);
    else if (more) append(out, "Showing %zu of %zu jobs\n", o->limit, o->limit + more);
    return 0;
}

/* gh already returns the run URL. Keep explicit repository arguments intact. */
static json_t *run_repository(const struct run_options *o, json_t *doc) {
    if (o->repo) return json_string(o->repo);
    const char *url = gh_string(doc, "url");
    const char *end = NULL;
    for (const char *p = url; p && (p = strstr(p, "/actions/runs/")); ++p) end = p;
    if (!end) return json_null();
    const char *mid = memrchr(url, '/', end - url);
    const char *start = mid ? memrchr(url, '/', mid - url) : NULL;
    if (!start || start + 1 == mid || mid + 1 == end) return json_null();
    return json_stringn(start + 1, end - start - 1);
}

static int render_run(const struct run_options *o, json_t *doc, json_t *previous, json_t **sample,
                      struct output *out) {
    json_t *jobs = json_object_get(doc, "jobs");
    if (!json_is_array(jobs) || !json_is_integer(json_object_get(doc, "attempt"))) return DEFER;
    json_auto_t *totals = json_object(), *shown = json_array();
    if (!totals || !shown) return DEFER;
    size_t i, count = 0;
    json_t *job;
    json_array_foreach(jobs, i, job) {
        const char *state = run_state(job);
        if (!state || !ascii(state) || !py_printable(state) || strchr(state, '\\')) return DEFER;
        json_t *n = json_object_get(totals, state);
        if (n) json_integer_set(n, json_integer_value(n) + 1);
        else if (json_object_set_new(totals, state, json_integer(1))) return DEFER;
        if (!o->brief || run_rank(state) < 2) ++count;
    }
    /* Stable priority order without a copy or sort of the full job list. */
    size_t take = count < o->limit ? count : o->limit;
    for (int rank = 0; rank < 4 && json_array_size(shown) < take; ++rank) {
        json_array_foreach(jobs, i, job) {
            const char *state = run_state(job);
            if (run_rank(state) != rank) continue;
            if (!run_job(shown, job, state, o->brief)) return DEFER;
            if (json_array_size(shown) == take) break;
        }
    }
    if (!out->json && o->id == 85) return run_text(o, doc, totals, shown, count - take, NULL, out);
    json_auto_t *result = o->brief ?
        json_pack("{s:O,s:O,s:O,s:O}", "databaseId", json_object_get(doc, "databaseId"),
                  "attempt", json_object_get(doc, "attempt"), "status", json_object_get(doc, "status"),
                  "conclusion", json_object_get(doc, "conclusion")) : json_copy(doc);
    if (!result || json_object_set(result, "jobs", shown) ||
        json_object_set_new(result, o->brief ? "jobs_more" : "jobs_total", json_integer(o->brief ? count - take : count)) ||
        json_object_set(result, "job_totals", totals) ||
        json_object_set_new(result, "repository", run_repository(o, doc))) return DEFER;
    if (o->id == 86) {
        *sample = json_copy(result);
        if (!*sample) return DEFER;
        if (previous && json_equal(previous, result)) return 0;
        if (!out->json) return run_text(o, doc, totals, shown, count - take, previous, out);
    }
    if (json_object_set_new(result, "read_event", json_string(previous ? "change" : "snapshot")) ||
        !render_value(out, result, true, 0)) return DEFER;
    append(out, "\n");
    return 0;
}

/* Keep the pending reply, the last visible state and the original deadline
 * together. An unusual response must never restart an already visible watch. */
static int run_resume(const struct run_options *o, struct capture *c, const char *const cmd[], json_t *previous) {
    char state[96];
    int fd = c->status ? c->err_fd : c->out_fd;
    off_t size = lseek(fd, 0, SEEK_END);
    if (size < 0 || (previous && json_dumpfd(previous, fd, JSON_COMPACT))) return 2;
    snprintf(state, sizeof(state), "%.17g:%jd", o->deadline, (intmax_t)size);
    if (setenv("_COPS_NATIVE_RUN_RESUME", state, 1)) return 2;
    return captured_compatibility(o->id, o->argc, o->argv, o->json, c, cmd, c->status != 0);
}

static int run_timeout(const struct run_options *o, json_t *previous, struct output *out) {
    if (!o->json) {
        append(out, "Actions read timed out after %gs\n", o->timeout);
        return 124;
    }
    json_auto_t *last = previous ? json_incref(previous) :
        json_pack("{s:o,s:o}", "repository", o->repo ? json_string(o->repo) : json_null(), "databaseId",
                  *o->number ? json_integer(strtoll(o->number, NULL, 10)) : json_null());
    out->capacity = 8192;
    out->json = true;
    if (last && !json_object_set_new(last, "read_event", json_string("timeout")) &&
        render_value(out, last, true, 0)) append(out, "\n");
    else out->overflow = true;
    if (!out->overflow) return 124;
    release_output(out);
    *out = (struct output){0};
    return 2;
}

enum { RUN_AGAIN = 300 };

static int run_select(struct run_options *o, json_t *rows, struct output *out) {
    if (!json_is_array(rows)) return DEFER;
    if (!json_array_size(rows)) {
        if (o->json) {
            out->json = true;
            out->capacity = 8192;
            append(out, "{\"repository\":");
            if (o->repo) write_json_string(out, o->repo);
            else append(out, "null");
            append(out, ",\"read_event\":\"no_match\"}\n");
        } else append(out, "No matching Actions run\n");
        return 1;
    }
    json_int_t id = json_integer_value(json_object_get(json_array_get(rows, 0), "databaseId"));
    if (id <= 0) return DEFER;
    snprintf(o->number, sizeof(o->number), "%" JSON_INTEGER_FORMAT, id);
    return RUN_AGAIN;
}

/* Return before sleeping so captures, job steps and rendered previews are
 * released between polls, even for runs with a long history. */
static int run_step(struct run_options *o, const char *const cmd[], json_t **previous, struct output *out) {
    double left = o->deadline - job_monotonic();
    if (left <= 0) return run_timeout(o, *previous, out);
    struct capture c;
    int rc = capture_argv(cmd, NULL, false, (int)(left * 1000) + 1, &c);
    if (rc == 124) return o->id == 86 ? run_timeout(o, *previous, out) : capture_timeout(cmd, left);
    if (rc) return *previous && rc == DEFER ? 2 : rc;
    if (c.status) rc = view_error(c.err_fd, cmd);
    else if (!*o->number) {
        json_auto_t *rows = view_document(c.out_fd, false);
        rc = run_select(o, rows, out);
    } else {
        json_auto_t *doc = gh_document(85, c.out_fd, cmd, o);
        const char *status = gh_string(doc, "status");
        json_auto_t *sample = NULL;
        OUTPUT_BUFFER(reply);
        reply.json = o->json;
        rc = status ? render_run(o, doc, *previous, &sample, &reply) : DEFER;
        if (!rc && (reply.overflow || (reply.large && !o->json && !render_preview(&reply)))) rc = DEFER;
        if (!rc && job_interrupted) rc = 130;
        if (!rc && !publish_output(&reply)) {
            rc = errno == EPIPE ? 0 : 2;
            capture_close(&c);
            return rc;
        }
        if (!rc && o->id == 86) {
            if (!strcmp(status, "completed")) {
                const char *end = gh_string(doc, "conclusion");
                rc = end && !strcmp(end, "success") ? 0 : 3;
            } else {
                json_decref(*previous);
                *previous = json_incref(sample);
                rc = RUN_AGAIN;
            }
        }
    }
    if (rc == DEFER) rc = run_resume(o, &c, cmd, *previous);
    capture_close(&c);
    return rc;
}

static size_t run_command(const struct run_options *o, const char **cmd) {
    size_t n = 0;
    cmd[n++] = "gh";
    cmd[n++] = "run";
    cmd[n++] = *o->number ? "view" : "list";
    if (*o->number) cmd[n++] = o->number;
    if (o->repo) {
        cmd[n++] = "--repo";
        cmd[n++] = o->repo;
    }
    return n;
}

static int run_inspect(int id, int argc, char **argv, bool json, struct output *out) {
    struct run_options o = {.id = id, .argc = argc, .argv = argv, .json = json, .limit = 10,
                            .timeout = id == 86 ? 300 : 30, .interval = 10};
    long number = 0, value;
    for (int i = 0; i < argc; ++i) {
        const char *s = argv[i], *n = numeric_option(argc, argv, &i, 'n', "--limit");
        if (n) {
            if (!positive(n, &value)) return DEFER;
            o.limit = (size_t)value;
        } else if (id == 86 && (n = numeric_option(argc, argv, &i, 0, "--interval"))) {
            if (!positive_seconds(n, &o.interval)) return DEFER;
        } else if ((n = numeric_option(argc, argv, &i, 0, "--timeout"))) {
            if (!positive_seconds(n, &o.timeout) || o.timeout > 2000000) return DEFER;
        } else if ((n = numeric_option(argc, argv, &i, 'w', "--workflow"))) o.workflow = n;
        else if ((n = numeric_option(argc, argv, &i, 'b', "--branch"))) o.branch = n;
        else if ((n = numeric_option(argc, argv, &i, 'c', "--commit"))) o.commit = n;
        else if (!strcmp(s, "--json")) o.json = true;
        else if (!strcmp(s, "-q") || !strcmp(s, "--brief")) o.brief = true;
        else if (*s == '-' || !valid_utf8(s)) return DEFER;
        else if (!o.repo) o.repo = s;
        else if (number || strlen(s) > 32 || !positive(s, &number)) return DEFER;
    }
    if (o.repo && !strchr(o.repo, '/')) {
        if (number || strlen(o.repo) > 32 || !positive(o.repo, &number)) return DEFER;
        o.repo = NULL;
    }
    if ((number && (o.workflow || o.branch || o.commit)) ||
        (id == 86 && o.brief && o.limit > 256)) return DEFER;
    o.deadline = job_monotonic() + o.timeout;
    if (id == 86) {
        if (!watch_signals()) return DEFER;
    } else signal(SIGPIPE, SIG_IGN);
    json_auto_t *previous = NULL;
    if (!number) {
        const char *list[17] = {0};
        size_t n = run_command(&o, list);
        list[n++] = "--all";
        list[n++] = "--limit";
        list[n++] = "1";
        list[n++] = "--json";
        list[n++] = "databaseId";
        const char *filters[] = {"--workflow", o.workflow, "--branch", o.branch, "--commit", o.commit};
        for (size_t i = 0; i < COUNT(filters); i += 2) {
            const char *v = filters[i + 1];
            if (!v) continue;
            if (!*v || *v == '-' || !valid_utf8(v)) return DEFER;
            list[n++] = filters[i];
            list[n++] = v;
        }
        int rc = run_step(&o, list, &previous, out);
        if (rc != RUN_AGAIN) return rc;
    } else snprintf(o.number, sizeof(o.number), "%ld", number);
    const char *cmd[9] = {0};
    size_t n = run_command(&o, cmd);
    cmd[n++] = "--json";
    cmd[n] = GH_RUN_FIELDS;
    while (!job_interrupted) {
        int rc = run_step(&o, cmd, &previous, out);
        if (rc != RUN_AGAIN) return rc;
        double next = job_monotonic() + o.interval;
        job_sleep(next < o.deadline ? next : o.deadline);
    }
    return 130;
}
