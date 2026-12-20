#ifdef COPS_JANSSON
/* Reuse the status and diff projections. Conflicts, unrepresentable
 * paths and --save use the Python handler, sharing the operation deadline. */
static void review_name(struct output *out, const char *path) {
    if (!py_printable(path) || *path == '"' || *path == ' ' || (*path && path[strlen(path) - 1] == ' '))
        write_json_string(out, path);
    else
        append(out, "%s", path);
}

/* Omit headers already present in the file rows. Hunk lines start with a
 * literal marker, so a line beginning "diff --git " always starts a file. */
static bool review_hunk(struct output *out, const char **cursor) {
    const char *p = *cursor;
    if (strncmp(p, "diff --git ", 11) || !(p = strchr(p, '\n'))) return false;
    for (++p; *p && strncmp(p, "diff --git ", 11);) {
        if (!strncmp(p, "@@ ", 3)) {
            const char *next = strstr(p, "\ndiff --git ");
            next = next ? next + 1 : p + strlen(p);
            if (next[-1] != '\n') return false;
            append_bytes(out, p, (size_t)(next - p));
            p = next;
            break;
        }
        const char *lf = strchr(p, '\n');
        if (!lf) return false;
        if (strncmp(p, "index ", 6) && strncmp(p, "--- ", 4) && strncmp(p, "+++ ", 4) &&
            strncmp(p, "rename from ", 12) && strncmp(p, "rename to ", 10))
            append_bytes(out, p, (size_t)(lf + 1 - p));
        p = lf + 1;
    }
    *cursor = p;
    return true;
}

/* A zero-length span in a zero-context Git hunk marks an insertion point.
 * It contributes no line on that side. Cross-check the complete numstat. */
static bool review_span(const char **cursor, char sign, json_t *ranges, json_int_t *remaining) {
    const char *p = *cursor;
    if (*p != sign || !isdigit((unsigned char)p[1])) return false;
    char *end;
    errno = 0;
    long first = strtol(p + 1, &end, 10), length = 1;
    if (*end == ',') {
        if (!isdigit((unsigned char)end[1])) return false;
        length = strtol(end + 1, &end, 10);
    }
    if (errno || *end != ' ' || length > *remaining) return false;
    if (length) {
        if (!first || first > LONG_MAX - (length - 1)) return false;
        json_t *pair = json_pack("[I,I]", (json_int_t)first, (json_int_t)(first + (length - 1)));
        if (!pair || json_array_append_new(ranges, pair)) return false;
        *remaining -= length;
    }
    *cursor = end + 1;
    return true;
}

static bool review_locations(json_t *group, const char *patch) {
    size_t i;
    json_t *files = json_object_get(group, "files"), *row;
    json_array_foreach(files, i, row) {
        if (strncmp(patch, "diff --git ", 11)) return false;
        json_auto_t *lines = json_pack("{s:[],s:[]}", "old", "new");
        json_t *added = json_object_get(row, "added");
        json_int_t plus = json_integer_value(added), minus = json_integer_value(json_object_get(row, "deleted"));
        if (!lines) return false;
        do {
            if (!strncmp(patch, "@@ ", 3)) {
                patch += 3;
                if (!review_span(&patch, '-', json_object_get(lines, "old"), &minus) ||
                    !review_span(&patch, '+', json_object_get(lines, "new"), &plus) ||
                    strncmp(patch, "@@", 2)) return false;
            }
            const char *lf = strchr(patch, '\n');
            if (!lf) return false;
            patch = lf + 1;
        } while (*patch && strncmp(patch, "diff --git ", 11));
        if (plus || minus || json_object_set(row, "lines", json_is_null(added) ? json_null() : lines))
            return false;
    }
    return !*patch || json_integer_value(json_object_get(group, "files_total")) > (json_int_t)json_array_size(files);
}

static void review_ranges(struct output *out, json_t *lines) {
    bool written = false;
    for (int side = 0; side < 2; ++side) {
        json_t *ranges = json_object_get(lines, side ? "new" : "old"), *pair;
        size_t i;
        json_array_foreach(ranges, i, pair) {
            json_int_t first = json_integer_value(json_array_get(pair, 0));
            json_int_t last = json_integer_value(json_array_get(pair, 1));
            append(out, "%s%" JSON_INTEGER_FORMAT, i ? "," : !side ? "-" : written ? " +" : "+", first);
            if (last != first) append(out, "-%" JSON_INTEGER_FORMAT, last);
            written = true;
        }
    }
    if (written) append(out, "\n");
}

static bool review_lines(struct output *out, json_t *group, json_t *tracked, int side, const char *patch) {
    json_t *files = json_object_get(group, "files");
    json_int_t total = json_integer_value(json_object_get(group, "files_total"));
    const char *diagnostics = json_string_value(json_object_get(group, "diagnostics"));
    if (!total && !*diagnostics) return !patch || !*patch;
    append(out, "%s +%" JSON_INTEGER_FORMAT " -%" JSON_INTEGER_FORMAT "\n",
           json_string_value(json_object_get(group, "scope")), json_integer_value(json_object_get(group, "added")),
           json_integer_value(json_object_get(group, "deleted")));
    if (*diagnostics) {
        append(out, "%s\n", diagnostics);
        if (json_is_true(json_object_get(group, "diagnostics_truncated")))
            append(out, "... more diagnostics with --save\n");
    }
    size_t i;
    json_t *row;
    json_array_foreach(files, i, row) {
        const char *path = json_string_value(json_object_get(row, "path"));
        const char *old = json_string_value(json_object_get(row, "old_path"));
        const char *status = json_string_value(json_object_get(tracked, path));
        if (status && status[side] != '.') append(out, "%c ", status[side]);
        json_t *added = json_object_get(row, "added");
        if (json_is_null(added)) append(out, "binary ");
        else append(out, "+%" JSON_INTEGER_FORMAT " -%" JSON_INTEGER_FORMAT " ",
                    json_integer_value(added), json_integer_value(json_object_get(row, "deleted")));
        if (old) {
            review_name(out, old);
            append(out, " -> ");
        }
        review_name(out, path);
        append(out, "\n");
        json_t *lines = json_object_get(row, "lines");
        if (json_is_object(lines)) review_ranges(out, lines);
        if (patch && !review_hunk(out, &patch)) return false;
    }
    if (total > (json_int_t)json_array_size(files))
        append(out, "+%" JSON_INTEGER_FORMAT " files\n", total - (json_int_t)json_array_size(files));
    else if (patch && *patch) return false;
    return true;
}

static int review_log(const char *root, const char *ref, const struct repo_options *opts, bool json, struct output *out) {
    if (!ref) return DEFER;
    char number[32];
    snprintf(number, sizeof(number), "%ld", opts->log);
    const char *cmd[] = {"git", "-C", root, "log", "-n", number, "--no-notes", "--no-show-signature",
        "--no-decorate", "--no-color", opts->full ? "--format=%H%x00%s" : "--format=%h%x00%s",
        "--end-of-options", ref, "--", NULL};
    REPO_DATA(data);
    data.bytes = data.small;
    if (strcmp(ref, "(initial)")) {
        int rc = repo_scoped(cmd, opts, &data, false);
        if (rc) return rc;
    }
    return write_commits(data.bytes, data.len, false, json, out);
}

/* --numstat can order files differently from status. Index just the visible
 * paths and look up their codes in the same capture used for the counts. */
static bool review_codes(struct repo_data *status, json_t *diffs, json_t *tracked) {
    if (!status->len) return true;
    size_t i, j;
    json_t *group, *file;
    json_array_foreach(diffs, i, group) {
        json_t *files = json_object_get(group, "files");
        json_array_foreach(files, j, file) {
            const char *path = json_string_value(json_object_get(file, "path"));
            if (json_object_set_new(tracked, path, json_null())) return false;
        }
    }
    if (!json_object_size(tracked)) return true;
    char *p = status->bytes, *end = p + status->len;
    struct repo_change row;
    int rc;
    while ((rc = repo_next_change(&p, end, NULL, &row)) > 0) {
        if (row.code[0] != '?' && json_object_get(tracked, row.path) &&
            json_object_set_new(tracked, row.path, json_string(row.code))) return false;
    }
    return !rc;
}

/* A short success needs no line counts. Check a few small, regular files
 * directly. Larger sets use the portable handler's batched directory diff. */
enum { REVIEW_NEW_LIMIT = 16 };

static int review_new_files(const char *root, const char *names[], size_t count) {
    struct stat before[REVIEW_NEW_LIMIT];
    char path[PATH_MAX], resolved[PATH_MAX];
    uint64_t budget = 32 * 1024 * 1024;
    for (size_t i = 0; i < count; ++i) {
        const char *name = names[i];
        if (!valid_utf8(name) || !py_printable(name) ||
            snprintf(path, sizeof(path), "%s/%s", root, name) >= (int)sizeof(path) ||
            !realpath(path, resolved) || strcmp(path, resolved) ||
            lstat(path, &before[i]) || !S_ISREG(before[i].st_mode)) return DEFER;
        /* One diagnostic per byte bounds even an all-newline file. */
        size_t cost = strlen(name) + 96;
        if ((uint64_t)before[i].st_size > budget / cost) return DEFER;
        budget -= before[i].st_size * cost;
    }

    for (size_t i = 0; i < count; ++i) {
        if (snprintf(path, sizeof(path), "./%s", names[i]) >= (int)sizeof(path)) return DEFER;
        const char *cmd[] = {"git", "-C", root, "diff", "--no-index", "--no-ext-diff",
                             "--no-textconv", "--no-color", "--check", "--", "/dev/null", path, NULL};
        REPO_DATA(check);
        check.reject_stderr = true;
        check.no_index = true;
        int rc = repo_git(cmd, &check, false);
        if (rc) return rc;
        if (check.len) return DEFER;
    }
    for (size_t i = 0; i < count; ++i) {
        struct stat after, *st = &before[i];
        if (snprintf(path, sizeof(path), "%s/%s", root, names[i]) >= (int)sizeof(path)) return DEFER;
        if (lstat(path, &after) || st->st_dev != after.st_dev || st->st_ino != after.st_ino ||
            st->st_mode != after.st_mode || st->st_size != after.st_size ||
            st->st_mtim.tv_sec != after.st_mtim.tv_sec || st->st_mtim.tv_nsec != after.st_mtim.tv_nsec ||
            st->st_ctim.tv_sec != after.st_ctim.tv_sec || st->st_ctim.tv_nsec != after.st_ctim.tv_nsec) {
            fprintf(stderr, "cops: %s: changed during untracked review\n", names[i]);
            return 2;
        }
    }
    return 0;
}

static int repo_review(int id, int argc, char **argv, bool json, struct output *out) {
    /* Source reviews use the same isolated Python environment as outlines. */
    for (int i = 0; i < argc; ++i)
        if (!strcmp(argv[i], "-S") || !strcmp(argv[i], "--symbols")) return SOURCE_READ;
    struct repo_options opts;
    if (!repo_options(id, argc, argv, &opts)) return DEFER;
    if (opts.check_new && (json || !opts.short_status)) return DEFER;
    out->capacity = 8192;
    out->json = json;
    /* Porcelain -z and diff --no-relative both report root-relative paths.
     * Text worktree reviews don't need to print the root itself. */
    struct repo_range refs = {0};
    const char *root = opts.path;
    char resolved[PATH_MAX];
    int rc;
    if (json || opts.check_new || opts.range || opts.npaths || getenv("GIT_DIR") || getenv("GIT_WORK_TREE")) {
        rc = repo_resolve(opts.path, opts.range, resolved, &refs);
        if (rc) return rc;
        root = resolved;
    }
    json_auto_t *branch = json_object(), *tracked = json_object(), *changes = json_array();
    json_auto_t *revisions = json_object(), *diffs = json_array();
    if (!branch || !tracked || !changes || !revisions || !diffs) return DEFER;
    bool sides[] = {false, false};
    const char *new_files[REVIEW_NEW_LIMIT];
    REPO_DATA(status);
    OUTPUT_BUFFER(untracked);
    long total = 0, unknown = 0;
    if (opts.range) {
        if (json_object_set_new(revisions, "base", json_string(refs.base)) ||
            json_object_set_new(revisions, "head", json_string(refs.head))) return DEFER;
        sides[0] = true;
    } else {
        const char *status_cmd[] = {"git", "-C", root, "status", "--porcelain=v2", "--branch", "-z",
                                    opts.check_new ? "--untracked-files=all" :
                                    opts.staged ? "--untracked-files=no" : "--untracked-files=normal", NULL};
        status.reject_stderr = opts.check_new;
        rc = repo_scoped(status_cmd, &opts, &status, false);
        if (rc) return rc;
        char *p = status.bytes, *end = p + status.len;
        if (status.len && end[-1] != 0) return DEFER;
        struct repo_change row;
        while ((rc = repo_next_change(&p, end, branch, &row)) > 0) {
            const char *code = row.code;
            if (opts.staged && (*code == '.' || *code == '?')) continue;
            if (strchr(code, 'U') || !strcmp(code, "DD") || !strcmp(code, "AA")) return DEFER;
            if (++total <= opts.limit && (json || opts.short_status) && !repo_add_change(changes, &row))
                return DEFER;
            if (!strcmp(code, "??")) {
                if (opts.check_new) {
                    if (unknown == REVIEW_NEW_LIMIT) return DEFER;
                    new_files[unknown++] = row.path;
                } else if (++unknown <= opts.limit && !json) {
                    if (!valid_utf8(row.path)) return DEFER;
                    append(&untracked, "?? ");
                    review_name(&untracked, row.path);
                    append(&untracked, "\n");
                }
            } else {
                sides[0] |= code[0] != '.';
                sides[1] |= code[1] != '.' && !opts.staged;
            }
        }
        if (rc || untracked.overflow) return DEFER;
        if (json) repo_clear(&status);
    }
    /* Only a bounded text preview benefits from a separate patch read.
     * JSON includes the complete patch even when the file list is short. */
    opts.patch_page = (!json || opts.locations) && opts.staged && total >= 256 && opts.limit <= 32;
    bool clean = total == 0, passed = true;
    REPO_DATA(first);
    REPO_DATA(second);
    struct repo_data *captures[] = {&first, &second};
    const char *patches[2] = {0};
    /* Passing short reviews need no line counts. Reuse both check
     * results if either side needs a full diagnostic. */
    bool short_text = opts.short_status && !json;
    if (short_text) {
        for (int i = 0; i < 2; ++i) {
            if (!sides[i]) continue;
            rc = repo_whitespace(root, i ? NULL : "--cached", &opts, captures[i]);
            if (rc) return rc;
            passed &= captures[i]->status == 0;
        }
        if (opts.check_new && unknown) {
            if (!passed) return DEFER;
            rc = review_new_files(root, new_files, unknown);
            if (rc) return rc;
        }
    }
    for (int i = 0; i < 2; ++i) {
        if (!sides[i] || (short_text && passed)) continue;
        const char *scope = opts.range ? opts.range : i ? "unstaged" : "staged";
        const char *spec = opts.range ? refs.spec : i ? NULL : "--cached";
        OUTPUT_BUFFER(raw);
        size_t index = json_array_size(diffs);
        struct repo_data *patch = opts.context >= 0 ? captures[index] : NULL;
        rc = repo_diff(root, scope, spec, &opts, true, &raw, &passed, patch,
                       short_text ? captures[i] : NULL);
        if (rc) return rc;
        json_auto_t *group = json_loadb(output_text(&raw), raw.size, 0, NULL);
        if (!group || json_array_append(diffs, group)) return DEFER;
        if (patch) {
            char *bytes = patch->bytes + patch->offset;
            size_t size = patch->len - patch->offset;
            if (memchr(bytes, 0, size)) return DEFER;
            if (opts.locations) {
                if (!review_locations(group, bytes)) return DEFER;
                repo_clear(patch);
            } else if (json) {
                if (json_object_set_new(group, "patch", json_stringn(bytes, size))) return DEFER;
                repo_clear(patch);
            } else {
                if (!valid_utf8(bytes)) return DEFER;
                patches[index] = bytes;
            }
        }
        if (json_integer_value(json_object_get(group, "files_total"))) clean = false;
    }
    OUTPUT_BUFFER(log);
    if (opts.log) {
        const char *ref = json_string_value(json_object_get(branch, "oid"));
        if (opts.range) {
            snprintf(refs.spec, sizeof(refs.spec), "%s..%s", refs.base, refs.head);
            ref = refs.spec;
        }
        rc = review_log(root, ref, &opts, json, &log);
        if (rc || log.overflow) return rc ? rc : DEFER;
    }
    if (json) {
        json_auto_t *result = json_pack("{s:s,s:O,s:b,s:b,s:O,s:I,s:O,s:[],s:O}",
                "root", root, "branch", branch, "clean", clean, "passed", passed, "revisions", revisions,
                "changes_total", (json_int_t)total, "changes", changes, "conflicts", "diffs", diffs);
        if (!result) return DEFER;
        if (opts.log) {
            json_auto_t *history = json_loadb(output_text(&log), log.size, 0, NULL);
            if (!history || json_object_update(result, history)) return DEFER;
        }
        if (opts.npaths) {
            json_t *paths = json_array();
            if (!paths || json_object_set_new(result, "pathspecs", paths)) return DEFER;
            for (size_t i = 0; i < opts.npaths; ++i)
                if (json_array_append_new(paths, json_string(opts.pathspecs[i]))) return DEFER;
        }
        if (!render_value(out, result, true, 0)) return DEFER;
        append(out, "\n");
    } else if (opts.quiet && clean && passed && !opts.full) {
        append(out, "clean\n");
        if (opts.log) append_bytes(out, output_text(&log), log.size);
    } else if (opts.short_status && passed && (clean || total)) {
        repo_paths(&opts, out);
        if (clean) append(out, "clean\n");
        size_t i;
        json_t *change;
        json_array_foreach(changes, i, change) {
            const char *code = json_string_value(json_object_get(change, "status"));
            const char *old = json_string_value(json_object_get(change, "original_path"));
            append(out, "%c%c ", code[0] == '.' ? ' ' : code[0], code[1] == '.' ? ' ' : code[1]);
            if (old) {
                review_name(out, old);
                append(out, " -> ");
            }
            review_name(out, json_string_value(json_object_get(change, "path")));
            append(out, "\n");
        }
        if (total > opts.limit) append(out, "+%ld files\n", total - opts.limit);
        if (opts.log) append_bytes(out, output_text(&log), log.size);
    } else {
        if (!review_codes(&status, diffs, tracked)) return DEFER;
        repo_clear(&status);
        repo_paths(&opts, out);
        if (!opts.range) {
            const char *head = json_string_value(json_object_get(branch, "head"));
            const char *oid = json_string_value(json_object_get(branch, "oid"));
            const char *ab = json_string_value(json_object_get(branch, "ab"));
            if (!head || !oid) return DEFER;
            append(out, opts.full ? "%s@%s " : "%s@%.8s ", head, !strcmp(oid, "(initial)") ? "unborn" : oid);
            if (ab && *ab) append(out, "%s ", ab);
        }
        if (opts.full && opts.range)
            append(out, "%s%s%s ", refs.base, strstr(opts.range, "...") ? "..." : "..", refs.head);
        else if (clean && (opts.range || opts.staged)) append(out, "%s ", opts.range ? opts.range : "staged");
        append(out, "%s\n", clean ? "clean" : passed ? "check OK" : "check FAILED");
        size_t i;
        json_t *group;
        json_array_foreach(diffs, i, group) {
            const char *scope = json_string_value(json_object_get(group, "scope"));
            if (!review_lines(out, group, tracked, !strcmp(scope, "unstaged"), patches[i])) return DEFER;
        }
        append_bytes(out, output_text(&untracked), untracked.size);
        if (unknown > opts.limit) append(out, "+%ld untracked\n", unknown - opts.limit);
        if (opts.log) {
            const char *key = opts.range ? refs.head : json_string_value(json_object_get(branch, "oid"));
            const char *history = output_text(&log);
            if (opts.full && key && !strncmp(history, key, strlen(key)) && history[strlen(key)] == ' ')
                append(out, "@%s", history + strlen(key));
            else append_bytes(out, history, log.size);
        }
    }
    return passed ? 0 : 1;
}
#endif
