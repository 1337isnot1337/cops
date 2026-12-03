#ifdef COPS_JANSSON
#include <time.h>

struct job_options {
    const char *path;
    bool watch, until_change;
    double timeout, interval;
};

struct job_snapshot {
    struct output file;
    char observed_at[40], updated_at[40], age[32];
    json_t *summary;
    bool terminal, failed;
};

static double job_monotonic(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (double)now.tv_sec + (double)now.tv_nsec * 1e-9;
}

static bool job_seconds(const char *value, double *seconds) {
    if (strspn(value, "+-0123456789.eE") != strlen(value)) return false;
    char *end;
    *seconds = strtod(value, &end);
    return !*end && *seconds > 0 && *seconds <= 31536000;
}

static bool job_options(struct job_options *options, int id, int argc, char **argv) {
    *options = (struct job_options){.watch = id != 1, .until_change = id == 154,
                                    .timeout = id == 1 ? 30 : 300, .interval = 5};
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (!strcmp(arg, "--timeout") || (options->watch && !strcmp(arg, "--interval"))) {
            double *seconds = !strcmp(arg, "--timeout") ? &options->timeout : &options->interval;
            if (++i == argc || !job_seconds(argv[i], seconds)) return false;
        } else if (options->watch && !strcmp(arg, "--until")) {
            if (++i == argc || (strcmp(argv[i], "terminal") && strcmp(argv[i], "change"))) return false;
            options->until_change = !strcmp(argv[i], "change");
        } else if (options->path || *arg == '-') {
            return false;
        } else {
            options->path = arg;
        }
    }
    return options->path != NULL;
}

static bool job_path(struct output *absolute, const char *path) {
    while (!strncmp(path, "./", 2)) path += 2;
    if (!*path) path = ".";
    if (strcmp(path, ".") && !simple_path(path)) return false;
    if (*path == '/') {
        append(absolute, "%s", path);
        return !absolute->overflow;
    }
    char *cwd = getcwd(NULL, 0);
    if (!cwd) return false;
    bool valid = valid_utf8(cwd);
    if (valid) {
        append(absolute, "%s", cwd);
        if (strcmp(path, ".")) append(absolute, "%s%s", strcmp(cwd, "/") ? "/" : "", path);
    }
    free(cwd);
    return valid && !absolute->overflow;
}

static bool job_source(struct output *source, const struct output *input) {
    struct stat info;
    if (stat(input->bytes, &info)) return false;
    if (!S_ISDIR(info.st_mode)) {
        *source = *input;
        return true;
    }
    const char *files[] = {"result.json", "status.json", "progress.json"};
    for (size_t i = 0; i < COUNT(files); ++i) {
        *source = *input;
        append(source, "%s%s", strcmp(input->bytes, "/") ? "/" : "", files[i]);
        if (source->overflow) return false;
        if (stat(source->bytes, &info)) {
            if (errno != ENOENT && errno != ENOTDIR) return false;
        } else if (S_ISREG(info.st_mode)) {
            return true;
        }
    }
    return false;
}

static bool job_iso(char *out, size_t capacity, time_t seconds, long micros) {
    if (micros == 1000000) {
        ++seconds;
        micros = 0;
    }
    struct tm utc;
    if (!gmtime_r(&seconds, &utc) || utc.tm_year < -1899 || utc.tm_year > 8099) return false;
    int size = snprintf(out, capacity, "%04d-%02d-%02dT%02d:%02d:%02d",
                        utc.tm_year + 1900, utc.tm_mon + 1, utc.tm_mday,
                        utc.tm_hour, utc.tm_min, utc.tm_sec);
    if (micros) size += snprintf(out + size, capacity - size, ".%06ld", micros);
    return snprintf(out + size, capacity - size, "+00:00") < (int)(capacity - size);
}

static size_t job_characters(const char *value) {
    size_t chars = 0;
    for (const unsigned char *p = (const unsigned char *)value; *p; ++p)
        if ((*p & 0xc0) != 0x80) ++chars;
    return chars;
}

static bool job_summary(struct job_snapshot *sample, json_t *doc) {
    const char *fields[] = {"job_id", "status", "state", "stage", "phase", "progress", "decision",
                            "coverage.search_complete", "message", "error"};
    sample->summary = json_object();
    if (!sample->summary) return false;
    for (size_t i = 0; i < COUNT(fields); ++i) {
        const char *field = fields[i];
        json_t *value = select_value(doc, field);
        if (!value) continue;
        struct output compact = {0};
        if (!render_value(&compact, value, true, 0) ||
            job_characters(compact.bytes) > (!strcmp(field, "error") ? 1200 : 400) ||
            json_object_set(sample->summary, field, value)) return false;
    }
    json_t *status = json_object_get(sample->summary, "status");
    if (!status) status = json_object_get(sample->summary, "state");
    const char *value = json_string_value(status);
    if (!value) return true;
    const char *failed[] = {"error", "failed", "cancelled", "canceled", "aborted"};
    const char *success[] = {"complete", "completed", "done", "success", "succeeded", "finished"};
    for (size_t i = 0; i < COUNT(failed); ++i)
        if (!strcasecmp(value, failed[i])) sample->terminal = sample->failed = true;
    for (size_t i = 0; i < COUNT(success); ++i)
        if (!strcasecmp(value, success[i])) sample->terminal = true;
    return true;
}

static bool job_observe(const struct output *input, struct job_snapshot *sample) {
    if (!job_source(&sample->file, input)) return false;
    struct timespec modified;
    json_t *doc = read_document(sample->file.bytes, &modified);
    bool ok = false;
    if (json_is_object(doc) && json_integer_value(json_object_get(doc, "pid")) <= 0 &&
        job_summary(sample, doc)) {
        struct timespec now;
        clock_gettime(CLOCK_REALTIME, &now);
        double stamp = (double)modified.tv_sec + (double)modified.tv_nsec * 1e-9;
        double age = ((double)now.tv_sec + (double)now.tv_nsec * 1e-9) - stamp;
        snprintf(sample->age, sizeof(sample->age), "%.1f", age < 0 ? 0.0 : age);
        double fraction = (stamp - (double)modified.tv_sec) * 1e6;
        long micros = (long)fraction;
        if (fraction - (double)micros > .5 ||
            (fraction - (double)micros == .5 && micros % 2)) ++micros;
        ok = job_iso(sample->observed_at, sizeof(sample->observed_at), now.tv_sec, now.tv_nsec / 1000) &&
             job_iso(sample->updated_at, sizeof(sample->updated_at), modified.tv_sec, micros);
    }
    json_decref(doc);
    return ok;
}

static bool job_render(struct output *out, const struct job_snapshot *sample, bool json, const char *event) {
    if (json) {
        append(out, "{\"file\":");
        write_json_string(out, sample->file.bytes);
        append(out, ",\"observed_at\":\"%s\",\"updated_at\":\"%s\",\"age_seconds\":%s,\"summary\":",
               sample->observed_at, sample->updated_at, sample->age);
        if (!render_value(out, sample->summary, true, 0)) return false;
        append(out, ",\"terminal\":%s,\"failed\":%s,\"process\":null",
               sample->terminal ? "true" : "false", sample->failed ? "true" : "false");
        if (event) append(out, ",\"event\":\"%s\"", event);
        append(out, "}\n");
    } else {
        append(out, "Job: %s\nUpdated: %s (%ss ago)\nSummary: ",
               sample->file.bytes, sample->updated_at, sample->age);
        if (!render_value(out, sample->summary, false, 0)) return false;
        append(out, "\nProcess: not checked; pass --pid PID\n");
    }
    return !out->overflow;
}

static int job_read(int id, int argc, char **argv, bool json, struct output *out) {
    struct job_options options;
    struct output input = {0};
    if (!job_options(&options, id, argc, argv) || !job_path(&input, options.path)) return DEFER;

    double deadline = job_monotonic() + options.timeout;
    struct job_snapshot sample = {0};
    int code = DEFER;
    if (job_observe(&input, &sample) && (!options.watch || (sample.terminal && job_monotonic() < deadline)) &&
        job_render(out, &sample, json, options.watch ? "initial" : NULL))
        code = sample.failed ? 3 : 0;
    json_decref(sample.summary);
    return code;
}
#endif
