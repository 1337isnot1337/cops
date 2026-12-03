#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <limits.h>
#include <signal.h>
#include <regex.h>
#include <stdarg.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

struct entry {
    int id;
    const char *name, *search, *brief, *full;
};
struct menu {
    const char *name, *children;
};
#include "commands.inc"

#define COUNT(a) (sizeof(a) / sizeof((a)[0]))
enum { DEFER = 256, RESUME_JOB_WATCH, TEXT_LIMIT = 6000 };

/* Publish only completed results. Larger responses use the regular artifact writer. */
struct output {
    char bytes[TEXT_LIMIT + 1];
    size_t size;
    bool overflow;
};

static void append(struct output *out, const char *format, ...) {
    if (out->overflow) return;
    va_list args;
    va_start(args, format);
    size_t left = sizeof(out->bytes) - out->size;
    int n = vsnprintf(out->bytes + out->size, left, format, args);
    va_end(args);
    if (n < 0 || (size_t)n >= left)
        out->overflow = true;
    else
        out->size += (size_t)n;
}

static bool ascii(const char *s) {
    for (; *s; ++s)
        if ((unsigned char)*s >= 128) return false;
    return true;
}

/* Byte-preserving output is identical to the reference for well-formed UTF-8. */
static bool valid_utf8(const char *text) {
    const unsigned char *p = (const unsigned char *)text;
    while (*p) {
        unsigned c = *p++;
        if (c < 128) continue;
        unsigned len = c >= 0xf0 ? 3 : c >= 0xe0 ? 2 : 1;
        if (c < 0xc2 || c > 0xf4 || (c == 0xe0 && *p < 0xa0) || (c == 0xed && *p >= 0xa0) ||
            (c == 0xf0 && *p < 0x90) || (c == 0xf4 && *p >= 0x90))
            return false;
        while (len--)
            if ((*p++ & 0xc0) != 0x80) return false;
    }
    return true;
}

static void write_json_string(struct output *out, const char *s) {
    append(out, "\"");
    for (; *s && !out->overflow; ++s) {
        switch (*s) {
        case '\\':
            append(out, "\\\\");
            break;
        case '"':
            append(out, "\\\"");
            break;
        case '\t':
            append(out, "\\t");
            break;
        case '\n':
            append(out, "\\n");
            break;
        case '\r':
            append(out, "\\r");
            break;
        case '\b':
            append(out, "\\b");
            break;
        case '\f':
            append(out, "\\f");
            break;
        default:
            if ((unsigned char)*s < 32)
                append(out, "\\u%04x", (unsigned char)*s);
            else
                append(out, "%c", *s);
        }
    }
    append(out, "\"");
}

static bool positive(const char *s, long *n) {
    if (!*s || strspn(s, "0123456789") != strlen(s)) return false;
    errno = 0;
    *n = strtol(s, NULL, 10);
    return !errno && *n > 0 && *n < LONG_MAX;
}

static const struct entry *by_id(const char *s, bool *json) {
    long n;
    if (*s == '0' || !positive(s, &n) || n > 999) return NULL;
    if (n >= json_offset) {
        *json = true;
        n -= json_offset;
    }
    for (size_t i = 0; i < COUNT(entries); ++i)
        if (entries[i].id == n) return &entries[i];
    return NULL;
}

static const struct entry *by_name(int argc, char **argv, int *used) {
    for (size_t i = 0; i < COUNT(entries); ++i) {
        const char *s = entries[i].name;
        int j = 0;
        while (j < argc && *s) {
            size_t len = strcspn(s, " ");
            if (len != strlen(argv[j]) || strncmp(s, argv[j], len)) break;
            ++j;
            s += len;
            if (*s) ++s;
        }
        if (!*s) {
            *used = j;
            return &entries[i];
        }
    }
    return NULL;
}

static int lookup(int argc, char **argv, struct output *out) {
    struct output query = {0};
    for (int i = 0; i < argc; ++i) {
        if (!*argv[i] || strchr(argv[i], ' ') || (!i && argv[i][0] == '-')) return DEFER;
        append(&query, "%s%s", i ? " " : "", argv[i]);
    }
    if (query.overflow) return DEFER;
    for (size_t i = 0; i < COUNT(entries); ++i)
        if (!strcmp(query.bytes, entries[i].name)) {
            append(out, "%d\n", entries[i].id);
            return 0;
        }
    for (size_t i = 0; i < COUNT(entries); ++i) {
        const char *name = entries[i].name;
        if (!argc || (!strncmp(name, query.bytes, query.size) && name[query.size] == ' '))
            append(out, "%d %s\n", entries[i].id, name);
    }
    return out->size ? 0 : 1;
}

struct hit {
    const struct entry *entry;
    int rank;
};
static int priority(const void *ap, const void *bp) {
    const struct hit *a = ap, *b = bp;
    return a->rank == b->rank ? a->entry->id - b->entry->id : a->rank - b->rank;
}

static int shell_frame(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    if (argc > 1 || (argc == 1 && strcmp(argv[0], "p"))) return DEFER;
    const char *guide = argc ? positional_frame_guide : frame_guide;
    if (json) {
        append(out, "{\"guide\":");
        write_json_string(out, guide);
        append(out, "}\n");
    } else {
        append(out, "%s\n", guide);
    }
    return 0;
}

static int query(int id, int argc, char **argv, bool json, struct output *out) {
    (void)id;
    struct output terms = {0};
    long limit = 8;
    for (int i = 0; i < argc; ++i) {
        if (!strcmp(argv[i], "-n") || !strcmp(argv[i], "--limit")) {
            if (++i == argc || !positive(argv[i], &limit)) return DEFER;
        } else {
            if (argv[i][0] == '-' || !ascii(argv[i])) return DEFER;
            append(&terms, " %s", argv[i]);
        }
    }
    if (terms.overflow) return DEFER;
    for (char *s = terms.bytes; *s; ++s)
        *s = (char)tolower((unsigned char)*s);
    struct output phrase = {0};
    char *words[32], *save = NULL;
    size_t count = 0;
    for (char *w = strtok_r(terms.bytes, " \r\n\t\v\f", &save); w;
         w = strtok_r(NULL, " \r\n\t\v\f", &save)) {
        if (count == COUNT(words)) return DEFER;
        append(&phrase, "%s%s", count ? " " : "", w);
        words[count++] = w;
    }
    if (!count) {
        if (json) {
            append(out, "{\"groups\":[");
            for (const char *s = groups; *s;) {
                size_t n = strcspn(s, " ");
                append(out, "%s\"%.*s\"", s == groups ? "" : ",", (int)n, s);
                s += n;
                if (*s) ++s;
            }
            append(out, "]}\n");
        } else
            append(out, "%s\n", groups);
        return 0;
    }
    bool numeric = count == 1 && strspn(words[0], "0123456789") == strlen(words[0]);
    bool offset = false;
    const struct entry *exact = numeric ? by_id(words[0], &offset) : NULL;
    struct hit hits[COUNT(entries)];
    size_t n = 0;
    for (size_t i = 0; i < COUNT(entries); ++i) {
        const struct entry *e = &entries[i];
        if (numeric && exact != e) continue;
        bool found = true, name_match = true;
        for (size_t j = 0; !numeric && j < count; ++j) {
            if (!strstr(e->search, words[j])) {
                found = false;
                break;
            }
            if (!strstr(e->name, words[j])) name_match = false;
        }
        if (found) hits[n++] = (struct hit){e, !strcmp(phrase.bytes, e->name) ? 0 : name_match ? 1 : 2};
    }
    qsort(hits, n, sizeof(*hits), priority);
    size_t show = n < (size_t)limit ? n : (size_t)limit;
    if (json) append(out, "{\"signatures\":[");
    for (size_t j = 0; j < show; ++j) {
        const struct entry *e = hits[j].entry;
        struct output line = {0};
        append(&line, "%d %s", e->id + (offset ? json_offset : 0), numeric ? e->full : e->brief);
        if (line.overflow) return DEFER;
        if (json) {
            if (j) append(out, ",");
            write_json_string(out, line.bytes);
        } else
            append(out, "%s\n", line.bytes);
    }
    if (json)
        append(out, "],\"more\":%zu}\n", n - show);
    else if (show < n)
        append(out, "+%zu\n", n - show);
    return n ? 0 : 1;
}

static bool simple_path(const char *s) {
    size_t n = strlen(s);
    return n && valid_utf8(s) && *s != '-' && *s != '~' && strcmp(s, ".") &&
           (n == 1 || s[n - 1] != '/') && strncmp(s, "./", 2) && !strstr(s, "//") &&
           !strstr(s, "/./") && !(n >= 2 && !strcmp(s + n - 2, "/."));
}

static void json_path(struct output *out, const char *path) {
    if (*path == '/') {
        write_json_string(out, path);
        return;
    }
    char *cwd = getcwd(NULL, 0);
    if (!cwd || !valid_utf8(cwd)) {
        free(cwd);
        out->overflow = true;
        return;
    }
    struct output full = {0};
    append(&full, "%s%s%s", cwd, strcmp(cwd, "/") ? "/" : "", path);
    if (full.overflow)
        out->overflow = true;
    else
        write_json_string(out, full.bytes);
    free(cwd);
}

static int file_stat(int id, int argc, char **argv, bool json, struct output *out) {
    if (argc != 1 || !simple_path(argv[0])) return DEFER;
    struct stat st;
    if (lstat(argv[0], &st)) return DEFER;
    if (id == 123) {
        if (json)
            append(out, "{\"mode\":\"%o\",\"file\":", (unsigned)(st.st_mode & 07777));
        else
            append(out, "%o\n", (unsigned)(st.st_mode & 07777));
    } else {
        if (json)
            append(out, "{\"size\":%jd,\"file\":", (intmax_t)st.st_size);
        else
            append(out, "%jd\n", (intmax_t)st.st_size);
    }
    if (json) {
        json_path(out, argv[0]);
        append(out, "}\n");
    }
    return 0;
}

struct range {
    long first, last;
};
static int range_order(const void *ap, const void *bp) {
    long a = ((const struct range *)ap)->first, b = ((const struct range *)bp)->first;
    return (a > b) - (a < b);
}

static bool parse_range(const char *s, struct range *r) {
    const char *dash = strchr(s, '-');
    if (!dash) {
        if (!positive(s, &r->first)) return false;
        r->last = r->first;
        return true;
    }
    char first[32];
    size_t n = (size_t)(dash - s);
    if (n >= sizeof(first)) return false;
    memcpy(first, s, n);
    first[n] = '\0';
    if (!positive(first, &r->first)) return false;
    if (!dash[1]) {
        r->last = LONG_MAX;
        return true;
    }
    return positive(dash + 1, &r->last) && r->first <= r->last;
}

static void emit_run(struct output *out, long a, long b, const char *line, bool json, bool first) {
    if (json) {
        append(out, "%s[%ld,%ld,", first ? "" : ",", a, b);
        write_json_string(out, line);
        append(out, "]");
    } else if (a == b)
        append(out, "%ld\t%s\n", a, line);
    else
        append(out, "%ld-%ld\t%s\n", a, b, line);
}

static FILE *open_regular(const char *path) {
    struct stat st;
    if (stat(path, &st) || !S_ISREG(st.st_mode)) return NULL;
    int fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) return NULL;
    if (fstat(fd, &st) || !S_ISREG(st.st_mode)) {
        close(fd);
        return NULL;
    }
    FILE *f = fdopen(fd, "rb");
    if (!f) close(fd);
    return f;
}

static int file_lines(int id, int argc, char **argv, bool json, struct output *out) {
    bool fold = id == 24, numbered = false;
    long limit = 40;
    const char *path = NULL;
    struct range ranges[64];
    size_t nr = 0;
    for (int i = 0; i < argc; ++i) {
        const char *arg = argv[i];
        if (!strcmp(arg, "-n") || !strcmp(arg, fold ? "--limit" : "--number")) {
            if (fold) {
                if (++i == argc || !positive(argv[i], &limit)) return DEFER;
            } else
                numbered = true;
        } else if (*arg == '-')
            return DEFER;
        else if (!path)
            path = arg;
        else if (nr == COUNT(ranges) || !parse_range(arg, &ranges[nr]))
            return DEFER;
        else {
            if (!fold && strchr(arg, '-')) return DEFER;
            ++nr;
        }
    }
    if (!path || !simple_path(path)) return DEFER;
    if (!fold) {
        if (nr != 2 || ranges[1].first < ranges[0].first) return DEFER;
        ranges[0].last = ranges[1].first;
        nr = 1;
    } else if (!nr)
        ranges[nr++] = (struct range){1, LONG_MAX};
    qsort(ranges, nr, sizeof(*ranges), range_order);
    size_t merged = 0;
    for (size_t i = 0; i < nr; ++i) {
        if (merged && ranges[i].first - 1 <= ranges[merged - 1].last) {
            if (ranges[i].last > ranges[merged - 1].last) ranges[merged - 1].last = ranges[i].last;
        } else
            ranges[merged++] = ranges[i];
    }
    nr = merged;
    FILE *stream = open_regular(path);
    if (!stream) return DEFER;
    if (json) {
        append(out, "{\"file\":");
        json_path(out, path);
        if (fold)
            append(out, ",\"runs\":[");
        else
            append(out, ",\"first\":%ld,\"lines\":[", ranges[0].first);
    }
    char *line = NULL, *previous = NULL;
    size_t capacity = 0, at = 0;
    long n = 0, first = 0, last = 0, runs = 0, resume = 0;
    bool old_lf = false;
    ssize_t size;
    int status = 0;
    while (n < ranges[nr - 1].last && !out->overflow &&
           (size = getline(&line, &capacity, stream)) >= 0) {
        ++n;
        while (at < nr && n > ranges[at].last)
            ++at;
        if (at == nr) break;
        if (n < ranges[at].first) continue;
        bool lf = size && line[size - 1] == '\n';
        if (lf) line[--size] = '\0';
        if ((size_t)size != strlen(line) || !valid_utf8(line)) {
            status = DEFER;
            break;
        }
        if (!fold) {
            if (json) {
                if (n != ranges[0].first) append(out, ",");
                write_json_string(out, line);
            } else {
                if (numbered) append(out, "%ld\t", n);
                append(out, "%s\n", line);
            }
        } else if (previous && n == last + 1 && lf == old_lf && !strcmp(previous, line)) {
            last = n;
        } else {
            if (previous) emit_run(out, first, last, previous, json, runs == 1);
            free(previous);
            previous = NULL;
            if (runs == limit) {
                resume = n;
                break;
            }
            if ((size_t)size > TEXT_LIMIT || !(previous = strdup(line))) {
                status = DEFER;
                break;
            }
            first = last = n;
            old_lf = lf;
            ++runs;
        }
    }
    if (ferror(stream)) status = DEFER;
    if (previous) emit_run(out, first, last, previous, json, runs == 1);
    free(previous);
    free(line);
    fclose(stream);
    if (json) {
        append(out, "]");
        if (fold) {
            if (resume)
                append(out, ",\"next\":%ld", resume);
            else
                append(out, ",\"next\":null");
        }
        append(out, "}\n");
    } else if (resume)
        append(out, "+%ld\n", resume);
    return status;
}

#if defined(COPS_MAIL) || defined(COPS_CRYPTO)
#include "plugin.inc"
#endif
#include "files.inc"
#include "json.inc"
#include "jobs.inc"
#include "trace.inc"
#include "capture.inc"
#include "mail_config.inc"
#include "fs_scan.inc"
#ifdef COPS_MAIL
#include "mail_loader.inc"
#include "mail.inc"
#include "mail_next.inc"
#include "mail_events.inc"
#endif
#include "git.inc"
#include "text.inc"
#include "search_reads.inc"
static int64_t repo_deadline_ms;
#include "git_reads.inc"
#include "repo_check.inc"
#include "lookup.inc"
#include "issues.inc"
#include "process_reads.inc"
#include "pytest.inc"

typedef int (*handler)(int, int, char **, bool, struct output *);

static handler implementation(int id) {
    switch (id) {
#ifdef COPS_MAIL
    case 170:
    case 171:
    case 172:
    case 173:
    case 174:
    case 175:
    case 176:
    case 177:
        return mail_command;
    case 178:
        return mail_next;
    case 179:
        return mail_events;
#endif
#ifdef COPS_JANSSON
    case 1:
    case 2:
    case 154:
        return job_read;
    case 3:
        return json_get;
    case 10:
        return search_read;
    case 110:
    case 111:
    case 112:
        return text_search;
    case 70:
    case 71:
    case 72:
    case 73:
    case 74:
    case 75:
        return issue_read;
#endif
#ifdef COPS_CRYPTO
    case 122:
        return file_hash;
#endif
    case 8:
        return query;
    case 9:
        return shell_frame;
    case 26:
        return pytest_run;
    case 21:
        return search_read;
    case 11:
    case 24:
        return file_lines;
    case 18:
    case 19:
        return source_lookup;
    case 20:
    case 25:
        return traceback;
    case 30:
        return git_blob_lines;
    case 31:
    case 42:
        return git_commits;
    case 32:
    case 39:
    case 40:
    case 43:
    case 46:
        return git_path_list;
    case 41:
        return git_divergence;
    case 44:
        return git_branch_refs;
    case 45:
        return git_tracked_count;
    case 48:
        return git_contains;
#ifdef COPS_JANSSON
    case 49:
        return repo_inspect;
#endif
    case 50:
    case 153:
        return repo_check;
    case 33:
    case 34:
    case 35:
    case 36:
    case 37:
    case 38:
        return git_scalar;
    case 120:
    case 121:
        return fs_scan;
    case 123:
    case 124:
        return file_stat;
    case 130:
    case 131:
        return process_link;
    case 132:
    case 133:
        return process_read;
    default:
        return NULL;
    }
}

static int dispatch(const char *name, int argc, char **argv, struct output *out) {
    bool json = false;
    const struct entry *entry = by_id(name, &json);
    if (!entry) {
        if (isdigit((unsigned char)*name)) return DEFER;
        if (argc == 1 && (!strcmp(argv[0], "-h") || !strcmp(argv[0], "--help"))) {
            append(out, "%s\n", root_help);
            return 0;
        }
        if (!argc) {
            append(out, "%s\n", groups);
            return 0;
        }
        if (!strcmp(argv[0], "id")) return lookup(argc - 1, argv + 1, out);
        if (argc == 1)
            for (size_t i = 0; i < COUNT(menus); ++i)
                if (!strcmp(argv[0], menus[i].name)) {
                    append(out, "%s\n", menus[i].children);
                    return 0;
                }
        if (!strcmp(argv[0], "--json")) {
            json = true;
            --argc;
            ++argv;
        }
        if (!argc || (json && isdigit((unsigned char)argv[0][0]))) return DEFER;
        int used = 1;
        entry = by_id(argv[0], &json);
        if (!entry) entry = by_name(argc, argv, &used);
        if (!entry) return DEFER;
        argc -= used;
        argv += used;
    }
    bool separator = false;
    for (int i = 0; i < argc; ++i)
        if (!strcmp(argv[i], "--")) separator = true;
    if (entry->id != 26 && !separator && argc && !strcmp(argv[argc - 1], "--json")) {
        json = true;
        --argc;
    }
    handler fn = implementation(entry->id);
    return fn ? fn(entry->id, argc, argv, json, out) : DEFER;
}

static int backend(char **argv, const char *job_resume) {
    char *path = realpath("/proc/self/exe", NULL);
    if (!path) {
        perror("cops");
        return 2;
    }
    char *slash = strrchr(path, '/');
    if (!slash) {
        free(path);
        return 2;
    }
    *slash = '\0';
    char *script = NULL;
    char deadline[32];
    snprintf(deadline, sizeof(deadline), "%" PRId64, repo_deadline_ms);
    if (repo_deadline_ms ? setenv("_COPS_NATIVE_REPO_DEADLINE_MS", deadline, 1)
                         : unsetenv("_COPS_NATIVE_REPO_DEADLINE_MS")) {
        perror("cops");
        free(path);
        return 2;
    }
    if (asprintf(&script, "%s/../cops.py", path) < 0 || setenv("_COPS_NATIVE_ARGV0", argv[0], 1) ||
        (job_resume ? setenv("_COPS_NATIVE_JOB_RESUME", job_resume, 1) : unsetenv("_COPS_NATIVE_JOB_RESUME"))) {
        perror("cops");
        free(path);
        free(script);
        return 2;
    }
    execv(script, argv);
    perror(script);
    free(path);
    free(script);
    return 2;
}

int main(int argc, char **argv) {
    const char *slash = strrchr(argv[0], '/');
    if (argc > 1 && !strcmp(argv[1], "--mail-call") &&
        !isdigit((unsigned char)(slash ? slash[1] : argv[0][0]))) {
#ifdef COPS_MAIL
        long id;
        if (argc < 4 || !positive(argv[2], &id) || id < 170 || id > 179 ||
            (strcmp(argv[3], "json") && strcmp(argv[3], "text"))) return 2;
        struct output out = {0};
        handler fn = implementation((int)id);
        int code = fn ? fn((int)id, argc - 4, argv + 4, !strcmp(argv[3], "json"), &out) : DEFER;
        if (code == DEFER || out.overflow) {
            fputs("cops: invalid mail arguments\n", stderr);
            return 2;
        }
        if (out.size && fwrite(out.bytes, 1, out.size, stdout) != out.size) return 2;
        return code;
#else
        fputs("cops: build mail with make, libcurl and Jansson\n", stderr);
        return 2;
#endif
    }
    if (argc == 2 && !strcmp(argv[1], "--native-ids") &&
        !isdigit((unsigned char)(slash ? slash[1] : argv[0][0]))) {
        for (size_t i = 0; i < COUNT(entries); ++i)
            if (implementation(entries[i].id)) printf("%d\n", entries[i].id);
        return 0;
    }
    struct output out = {0};
    int code = dispatch(slash ? slash + 1 : argv[0], argc - 1, argv + 1, &out);
    if (code == RESUME_JOB_WATCH) return backend(argv, out.bytes);
    if (code == DEFER || out.overflow) return backend(argv, NULL);
    signal(SIGPIPE, SIG_IGN);
    if (fwrite(out.bytes, 1, out.size, stdout) != out.size || fflush(stdout))
        return errno == EPIPE ? 0 : 2;
    return code;
}
